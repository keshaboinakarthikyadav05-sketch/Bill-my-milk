from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import uuid
import sqlalchemy as sa
from extensions import db
from app.models.billing import MonthlyBill, Payment
from app.models.dairy import (
    Customer,
    MilkPriceHistory,
    MilkType,
    StaffAssignment,
    StaffProfile,
)
from app.models.delivery import DailyConsumption
from app.models.user import User, UserSession
from app.services.audit_service import record_audit_log
from app.services.price_service import get_current_price_record, get_effective_price
from app.utils.money import quantize_money, to_decimal
from app.utils.passwords import (
    generate_customer_initial_password,
    generate_secure_temp_password,
    hash_password,
)
from app.utils.timezone import business_today, utc_now
from app.utils.validators import (
    is_strict_ten_digit_phone,
    is_valid_email,
    is_valid_phone,
    normalize_email,
    normalize_phone,
    phone_lookup_variants,
)

LITRE_PLACES = Decimal("0.001")


def normalize_regular_milk_quantity(raw_value) -> Decimal | None:
    if raw_value is None or raw_value == "":
        return None
    try:
        dec = raw_value if isinstance(raw_value, Decimal) else Decimal(str(raw_value).strip())
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Regular daily milk quantity must be a valid positive number.") from exc
    if not dec.is_finite() or dec <= Decimal("0"):
        raise ValueError("Regular daily milk quantity must be greater than 0 liters.")
    if dec > Decimal("100"):
        raise ValueError("Regular daily milk quantity cannot exceed 100 liters.")
    return dec.quantize(LITRE_PLACES, rounding=ROUND_HALF_UP)


def regular_quantity_to_ml(litres: Decimal | None) -> int | None:
    if litres is None:
        return None
    return int((to_decimal(litres) * Decimal(1000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _next_customer_code() -> str:
    existing_codes = db.session.scalars(
        sa.select(Customer.customer_code)
        .where(Customer.customer_code.like("CUST-%"))
        .order_by(sa.func.length(Customer.customer_code).desc(), Customer.customer_code.desc())
        .limit(25)
    ).all()
    max_num = 0
    for code in existing_codes:
        if code and code.startswith("CUST-"):
            suffix = code.split("-", 1)[1]
            if suffix.isdigit():
                max_num = max(max_num, int(suffix))
    return f"CUST-{max_num + 1:04d}"


def compute_customer_outstanding_balances_bulk(
    customers: list[Customer],
) -> dict[uuid.UUID, Decimal]:
    if not customers:
        return {}
    cids = [c.id for c in customers]
    billed_rows = db.session.execute(
        sa.select(
            MonthlyBill.customer_id,
            sa.func.coalesce(
                sa.func.sum(MonthlyBill.milk_charges + MonthlyBill.adjustments_amount),
                0,
            ),
        )
        .where(
            MonthlyBill.customer_id.in_(cids),
            MonthlyBill.is_current.is_(True),
        )
        .group_by(MonthlyBill.customer_id)
    ).all()
    billed_map = {cid: to_decimal(val) for cid, val in billed_rows}

    paid_rows = db.session.execute(
        sa.select(
            Payment.customer_id,
            sa.func.coalesce(sa.func.sum(Payment.amount), 0),
        )
        .where(
            Payment.customer_id.in_(cids),
            Payment.is_voided.is_(False),
        )
        .group_by(Payment.customer_id)
    ).all()
    paid_map = {cid: to_decimal(val) for cid, val in paid_rows}

    return {
        c.id: quantize_money(
            to_decimal(c.opening_balance)
            + billed_map.get(c.id, Decimal("0.00"))
            - paid_map.get(c.id, Decimal("0.00"))
        )
        for c in customers
    }


def compute_customer_outstanding_balance(customer: Customer) -> Decimal:
    """
    Ledger invariant:
    outstanding = opening_balance + sum(current bills' (milk_charges + adjustments_amount)) - sum(valid payments)
    """
    billed_subq = (
        sa.select(
            sa.func.coalesce(
                sa.func.sum(MonthlyBill.milk_charges + MonthlyBill.adjustments_amount),
                0,
            )
        )
        .where(
            MonthlyBill.customer_id == customer.id,
            MonthlyBill.is_current.is_(True),
        )
        .scalar_subquery()
    )
    paid_subq = (
        sa.select(sa.func.coalesce(sa.func.sum(Payment.amount), 0))
        .where(
            Payment.customer_id == customer.id,
            Payment.is_voided.is_(False),
        )
        .scalar_subquery()
    )
    row = db.session.execute(sa.select(billed_subq, paid_subq)).first()
    billed_total = row[0] if row else 0
    paid_total = row[1] if row else 0
    return quantize_money(
        to_decimal(customer.opening_balance)
        + to_decimal(billed_total)
        - to_decimal(paid_total)
    )


def get_active_staff_assignment(customer_id: uuid.UUID) -> StaffAssignment | None:
    return db.session.scalar(
        sa.select(StaffAssignment).where(
            StaffAssignment.customer_id == customer_id,
            StaffAssignment.is_active.is_(True),
        )
    )


def serialize_customers_bulk(
    customers: list[Customer],
    *,
    include_balance: bool = True,
    target_date: date | None = None,
) -> list[dict]:
    if not customers:
        return []

    ref_date = target_date or business_today()
    cids = [c.id for c in customers]
    user_ids = [c.user_id for c in customers]
    milk_type_ids = list({c.milk_type_id for c in customers})

    users_map = {
        u.id: u
        for u in db.session.scalars(sa.select(User).where(User.id.in_(user_ids))).all()
    }
    milk_types_map = {
        mt.id: mt.to_dict()
        for mt in db.session.scalars(
            sa.select(MilkType).where(MilkType.id.in_(milk_type_ids))
        ).all()
    }

    assignment_rows = db.session.execute(
        sa.select(StaffAssignment.customer_id, StaffProfile)
        .join(StaffProfile, StaffProfile.id == StaffAssignment.staff_id)
        .where(
            StaffAssignment.customer_id.in_(cids),
            StaffAssignment.is_active.is_(True),
        )
    ).all()
    staff_map = {
        cid: {
            "id": str(sp.id),
            "full_name": sp.full_name,
            "phone": sp.phone,
            "assigned_area": sp.assigned_area,
        }
        for cid, sp in assignment_rows
    }

    price_rows = db.session.scalars(
        sa.select(MilkPriceHistory)
        .where(MilkPriceHistory.customer_id.in_(cids))
        .order_by(MilkPriceHistory.customer_id, MilkPriceHistory.effective_from.desc())
    ).all()
    effective_price_map: dict[uuid.UUID, Decimal] = {}
    current_price_map: dict[uuid.UUID, Decimal] = {}
    fallback_price_map: dict[uuid.UUID, Decimal] = {}
    for pr in price_rows:
        cid = pr.customer_id
        if cid not in fallback_price_map:
            fallback_price_map[cid] = quantize_money(pr.price_per_litre)
        if pr.effective_to is None and cid not in current_price_map:
            current_price_map[cid] = quantize_money(pr.price_per_litre)
        if (
            cid not in effective_price_map
            and pr.effective_from <= ref_date
            and (pr.effective_to is None or pr.effective_to >= ref_date)
        ):
            effective_price_map[cid] = quantize_money(pr.price_per_litre)

    balances_map = (
        compute_customer_outstanding_balances_bulk(customers)
        if include_balance
        else {}
    )

    serialized: list[dict] = []
    for customer in customers:
        cid = customer.id
        user_obj = users_map.get(customer.user_id)
        effective_price = (
            effective_price_map.get(cid)
            or current_price_map.get(cid)
            or fallback_price_map.get(cid)
            or Decimal("0.00")
        )
        data = {
            "id": str(cid),
            "user_id": str(customer.user_id),
            "customer_code": customer.customer_code,
            "username": user_obj.username if user_obj else customer.whatsapp_number,
            "email": user_obj.email if user_obj else None,
            "full_name": customer.full_name,
            "whatsapp_number": customer.whatsapp_number,
            "alternate_phone": customer.alternate_phone,
            "address": customer.address,
            "area": customer.area,
            "milk_type_id": str(customer.milk_type_id),
            "milk_type": milk_types_map.get(customer.milk_type_id),
            "regular_milk_quantity_litres": (
                f"{Decimal(customer.regular_milk_quantity_litres).quantize(LITRE_PLACES):.3f}"
                if customer.regular_milk_quantity_litres is not None
                else None
            ),
            "regular_milk_quantity_ml": regular_quantity_to_ml(
                customer.regular_milk_quantity_litres
            ),
            "current_price_per_litre": f"{effective_price:.2f}",
            "service_start_date": customer.service_start_date.isoformat(),
            "service_end_date": (
                customer.service_end_date.isoformat() if customer.service_end_date else None
            ),
            "morning_enabled": customer.morning_enabled,
            "evening_enabled": customer.evening_enabled,
            "is_active": customer.is_active,
            "is_deleted": bool(customer.is_deleted),
            "deleted_at": customer.deleted_at.isoformat() if customer.deleted_at else None,
            "deletion_reason": customer.deletion_reason,
            "whatsapp_opt_in": customer.whatsapp_opt_in,
            "opening_balance": f"{customer.opening_balance:.2f}",
            "notes": customer.notes,
            "assigned_staff": staff_map.get(cid),
            "must_change_password": (
                user_obj.must_change_password if user_obj else False
            ),
            "created_at": customer.created_at.isoformat() if customer.created_at else None,
        }
        if include_balance:
            data["outstanding_balance"] = f"{balances_map.get(cid, Decimal('0.00')):.2f}"
        serialized.append(data)
    return serialized


def serialize_customer(
    customer: Customer,
    *,
    include_balance: bool = True,
    target_date: date | None = None,
) -> dict:
    return serialize_customers_bulk(
        [customer], include_balance=include_balance, target_date=target_date
    )[0]


def create_customer(payload: dict, actor_user_id: uuid.UUID) -> tuple[Customer, str]:
    raw_whatsapp = payload.get("whatsapp_number")
    if not is_strict_ten_digit_phone(raw_whatsapp):
        raise ValueError(
            "WhatsApp number must contain exactly 10 digits (0-9 only, no +91, spaces, or special characters)."
        )
    whatsapp = raw_whatsapp

    alt_phone = normalize_phone(payload.get("alternate_phone")) or None
    if alt_phone and not is_valid_phone(alt_phone):
        raise ValueError("Alternate phone number must contain 10 to 15 digits.")

    regular_qty = normalize_regular_milk_quantity(payload.get("regular_milk_quantity_litres"))

    milk_type = db.session.get(MilkType, payload["milk_type_id"])
    if milk_type is None or not milk_type.is_active:
        raise ValueError("Selected milk type does not exist or is inactive.")

    existing_cust = db.session.scalar(
        sa.select(Customer).where(Customer.whatsapp_number == whatsapp)
    )
    if existing_cust is not None:
        if existing_cust.is_deleted:
            raise ValueError(
                f"An archived customer ({existing_cust.customer_code} - {existing_cust.full_name}) already uses this WhatsApp number. Restore the archived customer instead."
            )
        raise ValueError("A customer with this WhatsApp number already exists.")

    phone_variants = phone_lookup_variants(whatsapp)
    if phone_variants:
        dup_phone_user = db.session.scalar(
            sa.select(User)
            .outerjoin(StaffProfile, StaffProfile.user_id == User.id)
            .outerjoin(Customer, Customer.user_id == User.id)
            .where(
                sa.or_(
                    User.mobile_number.in_(phone_variants),
                    StaffProfile.phone.in_(phone_variants),
                    Customer.whatsapp_number.in_(phone_variants),
                )
            )
        )
        if dup_phone_user is not None:
            raise ValueError("This WhatsApp number is already registered with another account.")

    email_val: str | None = None
    if payload.get("email"):
        email_val = normalize_email(payload["email"])
        if not is_valid_email(email_val):
            raise ValueError("Customer email address is invalid.")
        dup_email = db.session.scalar(
            sa.select(User).where(sa.func.lower(User.email) == email_val)
        )
        if dup_email is not None:
            raise ValueError("This email address is already registered with another account.")

    existing_user = db.session.scalar(
        sa.select(User).where(sa.func.lower(User.username) == whatsapp.lower())
    )
    if existing_user is not None:
        raise ValueError("Username (WhatsApp number) is already registered.")

    staff_profile = None
    if payload.get("assigned_staff_id"):
        staff_profile = db.session.get(StaffProfile, payload["assigned_staff_id"])
        if staff_profile is None or not staff_profile.is_active:
            raise ValueError("Assigned staff member does not exist or is inactive.")

    temp_password = generate_customer_initial_password(payload["full_name"], whatsapp)
    user = User(
        username=whatsapp,
        display_name=payload["full_name"].strip(),
        email=email_val,
        mobile_number=whatsapp,
        role="customer",
        password_hash=hash_password(temp_password),
        must_change_password=True,
        is_active=payload.get("is_active", True),
    )
    db.session.add(user)
    db.session.flush()

    customer = Customer(
        user_id=user.id,
        customer_code=_next_customer_code(),
        full_name=payload["full_name"].strip(),
        whatsapp_number=whatsapp,
        alternate_phone=alt_phone,
        address=payload["address"].strip(),
        area=(payload.get("area") or "").strip() or None,
        milk_type_id=milk_type.id,
        regular_milk_quantity_litres=regular_qty,
        service_start_date=payload["service_start_date"],
        service_end_date=payload.get("service_end_date"),
        morning_enabled=payload.get("morning_enabled", True),
        evening_enabled=payload.get("evening_enabled", False),
        is_active=payload.get("is_active", True),
        whatsapp_opt_in=payload.get("whatsapp_opt_in", True),
        opening_balance=quantize_money(payload.get("opening_balance", "0.00")),
        notes=payload.get("notes"),
    )
    db.session.add(customer)
    db.session.flush()

    price = quantize_money(payload["price_per_litre"])
    price_history = MilkPriceHistory(
        customer_id=customer.id,
        price_per_litre=price,
        effective_from=customer.service_start_date,
        effective_to=None,
        created_by_user_id=actor_user_id,
        reason="Initial rate on customer registration",
    )
    db.session.add(price_history)

    if staff_profile is not None:
        assignment = StaffAssignment(
            customer_id=customer.id,
            staff_id=staff_profile.id,
            assigned_by_user_id=actor_user_id,
            effective_from=customer.service_start_date,
            is_active=True,
            notes="Initial staff assignment",
        )
        db.session.add(assignment)

    record_audit_log(
        action="customer.created",
        entity_type="customer",
        entity_id=str(customer.id),
        actor_user_id=actor_user_id,
        after_state={
            "customer_code": customer.customer_code,
            "full_name": customer.full_name,
            "whatsapp_number": customer.whatsapp_number,
            "milk_type_id": str(customer.milk_type_id),
            "regular_milk_quantity_litres": (
                f"{regular_qty:.3f}" if regular_qty is not None else None
            ),
            "price_per_litre": f"{price:.2f}",
        },
    )
    db.session.commit()
    return customer, temp_password


def update_customer(
    customer: Customer, payload: dict, actor_user_id: uuid.UUID
) -> Customer:
    before = {
        "full_name": customer.full_name,
        "whatsapp_number": customer.whatsapp_number,
        "address": customer.address,
        "area": customer.area,
        "milk_type_id": str(customer.milk_type_id),
        "regular_milk_quantity_litres": (
            f"{Decimal(customer.regular_milk_quantity_litres):.3f}"
            if customer.regular_milk_quantity_litres is not None
            else None
        ),
        "morning_enabled": customer.morning_enabled,
        "evening_enabled": customer.evening_enabled,
        "is_active": customer.is_active,
        "service_start_date": customer.service_start_date.isoformat(),
        "service_end_date": (
            customer.service_end_date.isoformat() if customer.service_end_date else None
        ),
    }

    if "whatsapp_number" in payload:
        raw_whatsapp = payload["whatsapp_number"]
        if raw_whatsapp != customer.whatsapp_number:
            if not is_strict_ten_digit_phone(raw_whatsapp):
                raise ValueError(
                    "WhatsApp number must contain exactly 10 digits (0-9 only, no +91, spaces, or special characters)."
                )
            whatsapp = raw_whatsapp
            dup_cust = db.session.scalar(
                sa.select(Customer).where(
                    Customer.whatsapp_number == whatsapp, Customer.id != customer.id
                )
            )
            phone_variants = phone_lookup_variants(whatsapp)
            dup_user = db.session.scalar(
                sa.select(User)
                .outerjoin(StaffProfile, StaffProfile.user_id == User.id)
                .where(
                    User.id != customer.user_id,
                    sa.or_(
                        sa.func.lower(User.username) == whatsapp.lower(),
                        User.mobile_number.in_(phone_variants),
                        StaffProfile.phone.in_(phone_variants),
                    ),
                )
            )
            if dup_cust or dup_user:
                raise ValueError("WhatsApp number is already used by another account.")
            customer.whatsapp_number = whatsapp
            if customer.user:
                customer.user.username = whatsapp
                customer.user.mobile_number = whatsapp

    if "email" in payload:
        raw_email = (payload.get("email") or "").strip()
        if not raw_email:
            if customer.user and customer.user.email is not None:
                customer.user.email = None
                customer.user.google_sub = None
                customer.user.google_linked_at = None
        else:
            email_val = normalize_email(raw_email)
            if not is_valid_email(email_val):
                raise ValueError("Customer email address is invalid.")
            dup_email = db.session.scalar(
                sa.select(User).where(
                    sa.func.lower(User.email) == email_val,
                    User.id != customer.user_id,
                )
            )
            if dup_email is not None:
                raise ValueError("This email address is already used by another account.")
            if customer.user:
                if normalize_email(customer.user.email) != email_val:
                    customer.user.google_sub = None
                    customer.user.google_linked_at = None
                customer.user.email = email_val

    if "alternate_phone" in payload:
        alt = normalize_phone(payload.get("alternate_phone")) or None
        if alt and not is_valid_phone(alt):
            raise ValueError("Alternate phone must contain 10 to 15 digits.")
        customer.alternate_phone = alt

    if "full_name" in payload:
        customer.full_name = payload["full_name"].strip()
        if customer.user:
            customer.user.display_name = customer.full_name

    if "address" in payload:
        customer.address = payload["address"].strip()
    if "area" in payload:
        customer.area = (payload.get("area") or "").strip() or None
    if "milk_type_id" in payload:
        mt = db.session.get(MilkType, payload["milk_type_id"])
        if mt is None or not mt.is_active:
            raise ValueError("Selected milk type is invalid or inactive.")
        customer.milk_type_id = mt.id
    if "regular_milk_quantity_litres" in payload:
        reg_qty = normalize_regular_milk_quantity(payload["regular_milk_quantity_litres"])
        if reg_qty is None:
            raise ValueError("Regular daily milk quantity must be greater than 0 liters.")
        customer.regular_milk_quantity_litres = reg_qty

    new_start = payload.get("service_start_date", customer.service_start_date)
    new_end = payload.get("service_end_date", customer.service_end_date)
    if "service_end_date" in payload and payload["service_end_date"] is None:
        new_end = None
    if new_end and new_end < new_start:
        raise ValueError("Service end date cannot be earlier than service start date.")
    customer.service_start_date = new_start
    customer.service_end_date = new_end

    if "morning_enabled" in payload:
        customer.morning_enabled = payload["morning_enabled"]
    if "evening_enabled" in payload:
        customer.evening_enabled = payload["evening_enabled"]
    if not customer.morning_enabled and not customer.evening_enabled:
        raise ValueError("At least one session (morning or evening) must remain enabled.")

    if "whatsapp_opt_in" in payload:
        customer.whatsapp_opt_in = payload["whatsapp_opt_in"]
    if "notes" in payload:
        customer.notes = payload.get("notes")
    if "is_active" in payload:
        customer.is_active = payload["is_active"]
        if customer.user:
            customer.user.is_active = payload["is_active"]
            if not payload["is_active"]:
                db.session.execute(
                    sa.update(UserSession)
                    .where(
                        UserSession.user_id == customer.user.id,
                        UserSession.revoked_at.is_(None),
                    )
                    .values(revoked_at=utc_now())
                )

    after = {
        "full_name": customer.full_name,
        "whatsapp_number": customer.whatsapp_number,
        "address": customer.address,
        "area": customer.area,
        "milk_type_id": str(customer.milk_type_id),
        "regular_milk_quantity_litres": (
            f"{Decimal(customer.regular_milk_quantity_litres):.3f}"
            if customer.regular_milk_quantity_litres is not None
            else None
        ),
        "morning_enabled": customer.morning_enabled,
        "evening_enabled": customer.evening_enabled,
        "is_active": customer.is_active,
        "service_start_date": customer.service_start_date.isoformat(),
        "service_end_date": (
            customer.service_end_date.isoformat() if customer.service_end_date else None
        ),
    }

    record_audit_log(
        action="customer.updated",
        entity_type="customer",
        entity_id=str(customer.id),
        actor_user_id=actor_user_id,
        before_state=before,
        after_state=after,
    )
    db.session.commit()
    return customer


def reset_customer_password(
    customer: Customer,
    actor_user_id: uuid.UUID,
    new_password: str | None = None,
    require_change_on_login: bool = True,
) -> str:
    temp_pw = new_password or generate_secure_temp_password(10)
    user = customer.user
    now = utc_now()
    user.password_hash = hash_password(temp_pw)
    user.must_change_password = require_change_on_login
    user.password_changed_at = now
    user.failed_login_attempts = 0
    user.locked_until = None

    db.session.execute(
        sa.update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    record_audit_log(
        action="customer.password_reset",
        entity_type="customer",
        entity_id=str(customer.id),
        actor_user_id=actor_user_id,
    )
    db.session.commit()
    return temp_pw


def get_customer_deletion_summary(customer: Customer) -> dict:
    deliveries_count = (
        db.session.scalar(
            sa.select(sa.func.count(DailyConsumption.id)).where(
                DailyConsumption.customer_id == customer.id
            )
        )
        or 0
    )
    invoices_count = (
        db.session.scalar(
            sa.select(sa.func.count(MonthlyBill.id)).where(
                MonthlyBill.customer_id == customer.id
            )
        )
        or 0
    )
    payments_count = (
        db.session.scalar(
            sa.select(sa.func.count(Payment.id)).where(
                Payment.customer_id == customer.id
            )
        )
        or 0
    )
    outstanding = compute_customer_outstanding_balance(customer)
    return {
        "customer_id": str(customer.id),
        "customer_code": customer.customer_code,
        "full_name": customer.full_name,
        "whatsapp_number": customer.whatsapp_number,
        "is_active": customer.is_active,
        "is_deleted": bool(customer.is_deleted),
        "deliveries_count": int(deliveries_count),
        "invoices_count": int(invoices_count),
        "payments_count": int(payments_count),
        "outstanding_balance": f"{outstanding:.2f}",
        "financial_records_preserved": True,
        "deletion_mode": "soft_archive",
    }


def soft_delete_customer(
    customer: Customer, actor_user_id: uuid.UUID, reason: str | None = None
) -> dict:
    if customer.is_deleted:
        raise ValueError("Customer has already been archived/deleted.")

    now = utc_now()
    today = business_today()
    clean_reason = (reason or "").strip() or "Archived by administrator"

    before_state = {
        "is_active": customer.is_active,
        "is_deleted": bool(customer.is_deleted),
        "service_end_date": (
            customer.service_end_date.isoformat() if customer.service_end_date else None
        ),
    }

    customer.is_deleted = True
    customer.is_active = False
    customer.deleted_at = now
    customer.deleted_by_user_id = actor_user_id
    customer.deletion_reason = clean_reason
    if customer.service_end_date is None or customer.service_end_date > today:
        customer.service_end_date = max(customer.service_start_date, today)

    # Deactivate active route assignments so staff no longer see this customer
    active_assignments = db.session.scalars(
        sa.select(StaffAssignment).where(
            StaffAssignment.customer_id == customer.id,
            StaffAssignment.is_active.is_(True),
        )
    ).all()
    for assignment in active_assignments:
        assignment.is_active = False
        assignment.effective_to = max(assignment.effective_from, today)

    if customer.user:
        customer.user.is_active = False
        db.session.execute(
            sa.update(UserSession)
            .where(
                UserSession.user_id == customer.user.id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )

    summary = get_customer_deletion_summary(customer)
    record_audit_log(
        action="customer.soft_deleted",
        entity_type="customer",
        entity_id=str(customer.id),
        actor_user_id=actor_user_id,
        reason=clean_reason,
        before_state=before_state,
        after_state={
            "is_active": False,
            "is_deleted": True,
            "deleted_at": now.isoformat(),
            "deliveries_preserved": summary["deliveries_count"],
            "invoices_preserved": summary["invoices_count"],
            "payments_preserved": summary["payments_count"],
        },
    )
    db.session.commit()
    return summary


def restore_customer(
    customer: Customer, actor_user_id: uuid.UUID, *, reactivate: bool = True
) -> Customer:
    if not customer.is_deleted:
        raise ValueError("Customer is not deleted/archived.")

    before_state = {
        "is_deleted": True,
        "deleted_at": customer.deleted_at.isoformat() if customer.deleted_at else None,
        "deletion_reason": customer.deletion_reason,
        "is_active": customer.is_active,
    }

    customer.is_deleted = False
    customer.deleted_at = None
    customer.deleted_by_user_id = None
    customer.deletion_reason = None
    customer.is_active = bool(reactivate)
    if customer.service_end_date and customer.service_end_date <= business_today():
        customer.service_end_date = None

    if customer.user:
        customer.user.is_active = bool(reactivate)

    record_audit_log(
        action="customer.restored",
        entity_type="customer",
        entity_id=str(customer.id),
        actor_user_id=actor_user_id,
        before_state=before_state,
        after_state={
            "is_deleted": False,
            "is_active": customer.is_active,
        },
        reason="Restored from archived customers",
    )
    db.session.commit()
    return customer


def bulk_update_regular_quantities(
    updates: list[dict], actor_user_id: uuid.UUID
) -> list[Customer]:
    if not updates:
        raise ValueError("Provide at least one customer regular quantity update.")

    target_ids = [item["customer_id"] for item in updates]
    customers_map = {
        c.id: c
        for c in db.session.scalars(
            sa.select(Customer).where(Customer.id.in_(target_ids))
        ).all()
    }
    updated_customers: list[Customer] = []
    for item in updates:
        cid = item["customer_id"]
        cust = customers_map.get(cid)
        if cust is None or cust.is_deleted:
            raise ValueError(f"Customer {cid} not found or is archived.")
        if not cust.is_active:
            raise ValueError(
                f"Customer '{cust.full_name}' ({cust.customer_code}) is inactive and cannot be bulk-updated."
            )
        reg_qty = normalize_regular_milk_quantity(item["regular_milk_quantity_litres"])
        if reg_qty is None:
            raise ValueError(
                f"Regular daily milk quantity for {cust.full_name} must be greater than 0 liters."
            )
        before_qty = (
            f"{Decimal(cust.regular_milk_quantity_litres):.3f}"
            if cust.regular_milk_quantity_litres is not None
            else None
        )
        cust.regular_milk_quantity_litres = reg_qty
        record_audit_log(
            action="customer.regular_quantity_updated",
            entity_type="customer",
            entity_id=str(cust.id),
            actor_user_id=actor_user_id,
            before_state={"regular_milk_quantity_litres": before_qty},
            after_state={"regular_milk_quantity_litres": f"{reg_qty:.3f}"},
            reason="Bulk regular daily milk quantity update",
        )
        updated_customers.append(cust)

    db.session.commit()
    return updated_customers
