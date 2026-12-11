from datetime import date
from decimal import Decimal
import uuid
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from extensions import db
from app.models.dairy import Customer, StaffAssignment, StaffProfile
from app.models.delivery import CustomerCorrectionRequest, DailyConsumption
from app.services.audit_service import record_audit_log
from app.services.price_service import get_effective_price
from app.utils.money import compute_daily_charge, quantize_money
from app.utils.timezone import utc_now


def _validate_customer_schedule_for_date(
    customer: Customer, delivery_date: date, session: str
):
    if customer.is_deleted:
        raise ValueError(f"Customer '{customer.full_name}' has been archived/deleted.")
    if not customer.is_active:
        raise ValueError(f"Customer '{customer.full_name}' is inactive.")
    if delivery_date < customer.service_start_date:
        raise ValueError(
            f"Delivery date {delivery_date.isoformat()} is before service start date "
            f"({customer.service_start_date.isoformat()}) for '{customer.full_name}'."
        )
    if customer.service_end_date and delivery_date > customer.service_end_date:
        raise ValueError(
            f"Delivery date {delivery_date.isoformat()} is after service end date "
            f"({customer.service_end_date.isoformat()}) for '{customer.full_name}'."
        )
    if session == "morning" and not customer.morning_enabled:
        raise ValueError(
            f"Morning delivery is not enabled for customer '{customer.full_name}'."
        )
    if session == "evening" and not customer.evening_enabled:
        raise ValueError(
            f"Evening delivery is not enabled for customer '{customer.full_name}'."
        )


def serialize_deliveries_bulk(records: list[DailyConsumption]) -> list[dict]:
    if not records:
        return []

    cust_ids = list({r.customer_id for r in records})
    staff_ids = list({r.staff_id for r in records if r.staff_id is not None})

    cust_rows = db.session.execute(
        sa.select(Customer.id, Customer.full_name, Customer.customer_code, Customer.area).where(
            Customer.id.in_(cust_ids)
        )
    ).all()
    cust_map = {cid: (fname, code, area) for cid, fname, code, area in cust_rows}

    staff_map: dict[uuid.UUID, str] = {}
    if staff_ids:
        staff_rows = db.session.execute(
            sa.select(StaffProfile.id, StaffProfile.full_name).where(
                StaffProfile.id.in_(staff_ids)
            )
        ).all()
        staff_map = {sid: sname for sid, sname in staff_rows}

    out: list[dict] = []
    for record in records:
        charge = (
            quantize_money(record.amount)
            if record.amount is not None
            else compute_daily_charge(record.quantity_ml, record.applicable_price_per_litre)
        )
        entry_type = record.entry_type or (
            "NOT_TAKEN" if record.status == "not_taken" else "ADD"
        )
        cinfo = cust_map.get(record.customer_id)
        out.append(
            {
                "id": str(record.id),
                "customer_id": str(record.customer_id),
                "customer_name": cinfo[0] if cinfo else None,
                "customer_code": cinfo[1] if cinfo else None,
                "area": cinfo[2] if cinfo else None,
                "staff_id": str(record.staff_id) if record.staff_id else None,
                "staff_name": staff_map.get(record.staff_id) if record.staff_id else None,
                "delivery_date": record.delivery_date.isoformat(),
                "session": record.session,
                "status": record.status,
                "entry_type": entry_type,
                "quantity_ml": record.quantity_ml,
                "quantity_litres": f"{record.quantity_ml / 1000:.3f}",
                "applicable_price_per_litre": f"{record.applicable_price_per_litre:.2f}",
                "amount": f"{charge:.2f}",
                "charge": f"{charge:.2f}",
                "notes": record.notes,
                "is_corrected": record.is_corrected,
                "correction_reason": record.correction_reason,
                "corrected_at": record.corrected_at.isoformat() if record.corrected_at else None,
                "created_at": record.created_at.isoformat() if record.created_at else None,
            }
        )
    return out


def serialize_delivery(record: DailyConsumption) -> dict:
    return serialize_deliveries_bulk([record])[0]


def _create_consumption_row(
    *,
    customer: Customer,
    delivery_date: date,
    session: str,
    status: str,
    quantity_ml: int,
    actor_user_id: uuid.UUID,
    staff_profile: StaffProfile | None = None,
    notes: str | None = None,
    entry_type: str | None = None,
) -> DailyConsumption:
    _validate_customer_schedule_for_date(customer, delivery_date, session)

    existing = db.session.scalar(
        sa.select(DailyConsumption).where(
            DailyConsumption.customer_id == customer.id,
            DailyConsumption.delivery_date == delivery_date,
            DailyConsumption.session == session,
        )
    )
    if existing is not None:
        raise ValueError(
            f"Duplicate entry: {session} delivery on {delivery_date.isoformat()} "
            f"already recorded for '{customer.full_name}'."
        )

    price = get_effective_price(customer.id, delivery_date)
    if price is None:
        raise ValueError(
            f"No effective milk price configured for '{customer.full_name}' on {delivery_date.isoformat()}."
        )

    assigned_staff_id = staff_profile.id if staff_profile else None
    if assigned_staff_id is None:
        assignment = db.session.scalar(
            sa.select(StaffAssignment).where(
                StaffAssignment.customer_id == customer.id,
                StaffAssignment.is_active.is_(True),
            )
        )
        if assignment:
            assigned_staff_id = assignment.staff_id

    normalized_ml = 0 if status == "not_taken" else int(quantity_ml)
    resolved_entry_type = (
        "NOT_TAKEN"
        if status == "not_taken"
        else (entry_type if entry_type in ("REGULAR", "ADD") else "ADD")
    )
    calculated_amount = (
        Decimal("0.00")
        if status == "not_taken"
        else compute_daily_charge(normalized_ml, price)
    )
    record = DailyConsumption(
        customer_id=customer.id,
        staff_id=assigned_staff_id,
        recorded_by_user_id=actor_user_id,
        delivery_date=delivery_date,
        session=session,
        quantity_ml=normalized_ml,
        status=status,
        entry_type=resolved_entry_type,
        applicable_price_per_litre=price,
        amount=calculated_amount,
        notes=(notes or "").strip() or None,
    )
    db.session.add(record)
    return record


def record_single_delivery(
    payload: dict,
    *,
    actor_user_id: uuid.UUID,
    staff_profile: StaffProfile | None = None,
) -> DailyConsumption:
    customer = db.session.get(Customer, payload["customer_id"])
    if customer is None:
        raise ValueError("Customer not found.")

    if staff_profile is not None:
        assignment = db.session.scalar(
            sa.select(StaffAssignment).where(
                StaffAssignment.customer_id == customer.id,
                StaffAssignment.staff_id == staff_profile.id,
                StaffAssignment.is_active.is_(True),
            )
        )
        if assignment is None:
            raise PermissionError("You are not assigned to this customer.")

    record = _create_consumption_row(
        customer=customer,
        delivery_date=payload["delivery_date"],
        session=payload["session"],
        status=payload["status"],
        quantity_ml=payload["quantity_ml"],
        actor_user_id=actor_user_id,
        staff_profile=staff_profile,
        notes=payload.get("notes"),
        entry_type=payload.get("entry_type"),
    )
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise ValueError(
            f"Duplicate delivery entry for {customer.full_name} on "
            f"{payload['delivery_date'].isoformat()} ({payload['session']})."
        ) from exc

    record_audit_log(
        action="delivery.recorded",
        entity_type="daily_consumption",
        entity_id=str(record.id),
        actor_user_id=actor_user_id,
        after_state={
            "customer_id": str(record.customer_id),
            "delivery_date": record.delivery_date.isoformat(),
            "session": record.session,
            "status": record.status,
            "quantity_ml": record.quantity_ml,
            "price": f"{record.applicable_price_per_litre:.2f}",
        },
    )
    db.session.commit()
    return record


def record_bulk_deliveries(
    payload: dict,
    *,
    actor_user_id: uuid.UUID,
    staff_profile: StaffProfile | None = None,
) -> list[DailyConsumption]:
    delivery_date: date = payload["delivery_date"]
    session: str = payload["session"]
    entries: list[dict] = payload["entries"]

    created_records: list[DailyConsumption] = []
    try:
        for entry in entries:
            customer = db.session.get(Customer, entry["customer_id"])
            if customer is None:
                raise ValueError(f"Customer {entry['customer_id']} not found.")

            if staff_profile is not None:
                assignment = db.session.scalar(
                    sa.select(StaffAssignment).where(
                        StaffAssignment.customer_id == customer.id,
                        StaffAssignment.staff_id == staff_profile.id,
                        StaffAssignment.is_active.is_(True),
                    )
                )
                if assignment is None:
                    raise PermissionError(
                        f"You are not assigned to customer '{customer.full_name}'."
                    )

            record = _create_consumption_row(
                customer=customer,
                delivery_date=delivery_date,
                session=session,
                status=entry["status"],
                quantity_ml=entry["quantity_ml"],
                actor_user_id=actor_user_id,
                staff_profile=staff_profile,
                notes=entry.get("notes"),
                entry_type=entry.get("entry_type"),
            )
            created_records.append(record)

        db.session.flush()
        for record in created_records:
            record_audit_log(
                action="delivery.recorded_bulk",
                entity_type="daily_consumption",
                entity_id=str(record.id),
                actor_user_id=actor_user_id,
                after_state={
                    "customer_id": str(record.customer_id),
                    "delivery_date": record.delivery_date.isoformat(),
                    "session": record.session,
                    "status": record.status,
                    "quantity_ml": record.quantity_ml,
                },
            )
        db.session.commit()
    except (ValueError, PermissionError):
        db.session.rollback()
        raise
    except IntegrityError as exc:
        db.session.rollback()
        raise ValueError(
            "One or more deliveries already exist for the selected date and session. "
            "No records were saved."
        ) from exc

    return created_records


def admin_correct_delivery(
    record: DailyConsumption,
    *,
    status: str,
    quantity_ml: int,
    reason: str,
    actor_user_id: uuid.UUID,
    notes: str | None = None,
) -> DailyConsumption:
    before_state = {
        "status": record.status,
        "quantity_ml": record.quantity_ml,
        "applicable_price_per_litre": f"{record.applicable_price_per_litre:.2f}",
        "notes": record.notes,
    }

    normalized_ml = 0 if status == "not_taken" else int(quantity_ml)
    record.status = status
    record.quantity_ml = normalized_ml
    record.entry_type = (
        "NOT_TAKEN"
        if status == "not_taken"
        else ("ADD" if record.entry_type != "REGULAR" else "REGULAR")
    )
    record.amount = (
        Decimal("0.00")
        if status == "not_taken"
        else compute_daily_charge(normalized_ml, record.applicable_price_per_litre)
    )
    if notes is not None:
        record.notes = notes.strip() or None
    record.is_corrected = True
    record.corrected_by_user_id = actor_user_id
    record.corrected_at = utc_now()
    record.correction_reason = reason.strip()

    after_state = {
        "status": record.status,
        "quantity_ml": record.quantity_ml,
        "applicable_price_per_litre": f"{record.applicable_price_per_litre:.2f}",
        "notes": record.notes,
        "correction_reason": record.correction_reason,
    }

    record_audit_log(
        action="delivery.corrected",
        entity_type="daily_consumption",
        entity_id=str(record.id),
        actor_user_id=actor_user_id,
        reason=record.correction_reason,
        before_state=before_state,
        after_state=after_state,
    )
    db.session.commit()
    return record


def get_pending_deliveries(
    target_date: date,
    session: str,
    *,
    staff_profile: StaffProfile | None = None,
) -> list[Customer]:
    stmt = sa.select(Customer).where(
        Customer.is_deleted.is_(False),
        Customer.is_active.is_(True),
        Customer.service_start_date <= target_date,
        sa.or_(
            Customer.service_end_date.is_(None),
            Customer.service_end_date >= target_date,
        ),
    )
    if session == "morning":
        stmt = stmt.where(Customer.morning_enabled.is_(True))
    else:
        stmt = stmt.where(Customer.evening_enabled.is_(True))

    if staff_profile is not None:
        stmt = stmt.join(
            StaffAssignment, StaffAssignment.customer_id == Customer.id
        ).where(
            StaffAssignment.staff_id == staff_profile.id,
            StaffAssignment.is_active.is_(True),
        )

    recorded_subq = sa.select(DailyConsumption.customer_id).where(
        DailyConsumption.delivery_date == target_date,
        DailyConsumption.session == session,
    )
    stmt = stmt.where(~Customer.id.in_(recorded_subq)).order_by(Customer.full_name.asc())
    return list(db.session.scalars(stmt).all())


def submit_customer_correction_request(
    customer: Customer, payload: dict, actor_user_id: uuid.UUID
) -> CustomerCorrectionRequest:
    req_date = payload["requested_date"]
    session = payload["session"]
    _validate_customer_schedule_for_date(customer, req_date, session)

    consumption = None
    if payload.get("consumption_id"):
        consumption = db.session.get(DailyConsumption, payload["consumption_id"])
        if consumption is None or consumption.customer_id != customer.id:
            raise ValueError("Referenced delivery record does not belong to your account.")
    else:
        consumption = db.session.scalar(
            sa.select(DailyConsumption).where(
                DailyConsumption.customer_id == customer.id,
                DailyConsumption.delivery_date == req_date,
                DailyConsumption.session == session,
            )
        )

    req = CustomerCorrectionRequest(
        customer_id=customer.id,
        consumption_id=consumption.id if consumption else None,
        requested_date=req_date,
        session=session,
        requested_status=payload["requested_status"],
        requested_quantity_ml=payload["requested_quantity_ml"],
        reason=payload["reason"].strip(),
        status="pending",
    )
    db.session.add(req)
    db.session.flush()

    record_audit_log(
        action="correction_request.submitted",
        entity_type="customer_correction_request",
        entity_id=str(req.id),
        actor_user_id=actor_user_id,
        reason=req.reason,
        after_state={
            "requested_date": req.requested_date.isoformat(),
            "session": req.session,
            "requested_status": req.requested_status,
            "requested_quantity_ml": req.requested_quantity_ml,
        },
    )
    db.session.commit()
    return req


def review_customer_correction_request(
    req: CustomerCorrectionRequest,
    *,
    decision: str,
    review_notes: str,
    actor_user_id: uuid.UUID,
) -> CustomerCorrectionRequest:
    if req.status != "pending":
        raise ValueError("This correction request has already been reviewed.")

    req.reviewed_by_user_id = actor_user_id
    req.review_notes = review_notes.strip()
    req.reviewed_at = utc_now()

    if decision == "reject":
        req.status = "rejected"
        record_audit_log(
            action="correction_request.rejected",
            entity_type="customer_correction_request",
            entity_id=str(req.id),
            actor_user_id=actor_user_id,
            reason=req.review_notes,
        )
        db.session.commit()
        return req

    # Approve: update existing consumption or insert missing record
    consumption = req.consumption
    if consumption is None:
        consumption = db.session.scalar(
            sa.select(DailyConsumption).where(
                DailyConsumption.customer_id == req.customer_id,
                DailyConsumption.delivery_date == req.requested_date,
                DailyConsumption.session == req.session,
            )
        )

    if consumption is not None:
        before = {
            "status": consumption.status,
            "quantity_ml": consumption.quantity_ml,
        }
        consumption.status = req.requested_status
        consumption.quantity_ml = req.requested_quantity_ml
        consumption.is_corrected = True
        consumption.corrected_by_user_id = actor_user_id
        consumption.corrected_at = utc_now()
        consumption.correction_reason = (
            f"Customer correction request approved: {req.review_notes}"
        )
        req.consumption_id = consumption.id
        record_audit_log(
            action="delivery.corrected_from_request",
            entity_type="daily_consumption",
            entity_id=str(consumption.id),
            actor_user_id=actor_user_id,
            reason=req.review_notes,
            before_state=before,
            after_state={
                "status": consumption.status,
                "quantity_ml": consumption.quantity_ml,
            },
        )
    else:
        customer = db.session.get(Customer, req.customer_id)
        if customer is None:
            raise ValueError("Customer not found.")
        consumption = _create_consumption_row(
            customer=customer,
            delivery_date=req.requested_date,
            session=req.session,
            status=req.requested_status,
            quantity_ml=req.requested_quantity_ml,
            actor_user_id=actor_user_id,
            notes=f"Created from approved correction request: {req.review_notes}",
        )
        db.session.flush()
        req.consumption_id = consumption.id

    req.status = "approved"
    record_audit_log(
        action="correction_request.approved",
        entity_type="customer_correction_request",
        entity_id=str(req.id),
        actor_user_id=actor_user_id,
        reason=req.review_notes,
    )
    db.session.commit()
    return req
