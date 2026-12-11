from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import uuid
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from extensions import db
from app.models.dairy import (
    Customer,
    MilkPriceHistory,
    StaffAssignment,
    StaffDailyRouteCompletion,
    StaffDailyRouteItem,
    StaffDailyRouteRun,
    StaffProfile,
)
from app.models.delivery import DailyConsumption
from app.permissions.decorators import staff_has_customer_access
from app.services.audit_service import record_audit_log
from app.services.customer_service import (
    LITRE_PLACES,
    compute_customer_outstanding_balance,
    compute_customer_outstanding_balances_bulk,
    regular_quantity_to_ml,
)
from app.services.delivery_service import _create_consumption_row, serialize_delivery
from app.services.price_service import get_current_price_record, get_effective_price
from app.utils.money import compute_daily_charge, quantize_money
from app.utils.timezone import business_today, format_business_iso, utc_now


def _rebalance_positions(ordered_items: list[StaffDailyRouteItem]) -> None:
    """
    Atomically renumber route items cleanly using a temporary positive offset
    so unique (staff_id, position) and check (position >= 1) constraints
    never fail mid-flush on PostgreSQL.
    """
    if not ordered_items:
        return
    temp_offset = len(ordered_items) + 10000
    for idx, item in enumerate(ordered_items, start=1):
        item.position = temp_offset + idx
    db.session.flush()
    for idx, item in enumerate(ordered_items, start=1):
        item.position = idx
    db.session.flush()


def _load_authorized_route_items(staff_id: uuid.UUID) -> list[StaffDailyRouteItem]:
    """Return ordered route items scoped strictly to customers actively assigned to this staff member."""
    return list(
        db.session.scalars(
            sa.select(StaffDailyRouteItem)
            .options(joinedload(StaffDailyRouteItem.customer).joinedload(Customer.milk_type))
            .join(Customer, Customer.id == StaffDailyRouteItem.customer_id)
            .join(
                StaffAssignment,
                sa.and_(
                    StaffAssignment.customer_id == Customer.id,
                    StaffAssignment.staff_id == staff_id,
                    StaffAssignment.is_active.is_(True),
                ),
            )
            .where(
                StaffDailyRouteItem.staff_id == staff_id,
                Customer.is_deleted.is_(False),
            )
            .order_by(StaffDailyRouteItem.position.asc(), StaffDailyRouteItem.created_at.asc())
        ).all()
    )


def _serialize_route_delivery(rec: DailyConsumption | None) -> dict | None:
    if rec is None:
        return None
    amount = (
        quantize_money(rec.amount)
        if rec.amount is not None
        else compute_daily_charge(rec.quantity_ml, rec.applicable_price_per_litre)
    )
    entry_type = rec.entry_type or ("NOT_TAKEN" if rec.status == "not_taken" else "ADD")
    return {
        "id": str(rec.id),
        "status": rec.status,
        "entry_type": entry_type,
        "quantity_ml": rec.quantity_ml,
        "quantity_litres": f"{rec.quantity_ml / 1000:.3f}",
        "applicable_price_per_litre": f"{rec.applicable_price_per_litre:.2f}",
        "amount": f"{amount:.2f}",
    }


def _build_session_progress(serialized_items: list[dict], session_name: str) -> dict:
    enabled_key = "morning_enabled" if session_name == "morning" else "evening_enabled"
    eligible = [
        row
        for row in serialized_items
        if row["customer"]["in_service_today"] and row["customer"][enabled_key]
    ]
    total_customers = len(eligible)
    saved_count = 0
    delivered_count = 0
    not_taken_count = 0
    total_ml = 0
    for row in eligible:
        rec = row["today_deliveries"].get(session_name)
        if rec is not None:
            saved_count += 1
            total_ml += int(rec["quantity_ml"])
            if rec["status"] == "not_taken":
                not_taken_count += 1
            else:
                delivered_count += 1

    pending_count = max(0, total_customers - saved_count)
    progress_pct = (
        round((saved_count / total_customers) * 100.0, 2)
        if total_customers > 0
        else 0.0
    )
    return {
        "session": session_name,
        "total_customers": total_customers,
        "saved_count": saved_count,
        "delivered_count": delivered_count,
        "not_taken_count": not_taken_count,
        "pending_count": pending_count,
        "total_ml": total_ml,
        "total_litres": f"{total_ml / 1000:.3f}",
        "progress_percentage": progress_pct,
    }


def get_staff_daily_route(staff: StaffProfile, target_date: date | None = None) -> dict:
    route_date = target_date or business_today()
    items = _load_authorized_route_items(staff.id)
    customer_ids = [item.customer_id for item in items]

    completions_map: dict[uuid.UUID, StaffDailyRouteCompletion] = {}
    deliveries_map: dict[tuple[uuid.UUID, str], DailyConsumption] = {}
    price_map: dict[uuid.UUID, Decimal] = {}
    balances_map: dict[uuid.UUID, Decimal] = {}

    if customer_ids:
        comp_rows = db.session.scalars(
            sa.select(StaffDailyRouteCompletion).where(
                StaffDailyRouteCompletion.staff_id == staff.id,
                StaffDailyRouteCompletion.route_date == route_date,
                StaffDailyRouteCompletion.customer_id.in_(customer_ids),
            )
        ).all()
        completions_map = {c.customer_id: c for c in comp_rows}

        deliv_rows = db.session.scalars(
            sa.select(DailyConsumption).where(
                DailyConsumption.customer_id.in_(customer_ids),
                DailyConsumption.delivery_date == route_date,
            )
        ).all()
        deliveries_map = {(d.customer_id, d.session): d for d in deliv_rows}

        price_rows = db.session.scalars(
            sa.select(MilkPriceHistory)
            .where(MilkPriceHistory.customer_id.in_(customer_ids))
            .order_by(MilkPriceHistory.customer_id, MilkPriceHistory.effective_from.desc())
        ).all()
        cur_price_map: dict[uuid.UUID, Decimal] = {}
        fallback_price_map: dict[uuid.UUID, Decimal] = {}
        for pr in price_rows:
            if pr.customer_id not in fallback_price_map:
                fallback_price_map[pr.customer_id] = quantize_money(pr.price_per_litre)
            if pr.effective_to is None and pr.customer_id not in cur_price_map:
                cur_price_map[pr.customer_id] = quantize_money(pr.price_per_litre)
            if (
                pr.customer_id not in price_map
                and pr.effective_from <= route_date
                and (pr.effective_to is None or pr.effective_to >= route_date)
            ):
                price_map[pr.customer_id] = quantize_money(pr.price_per_litre)
        for cid in customer_ids:
            if cid not in price_map:
                price_map[cid] = cur_price_map.get(cid) or fallback_price_map.get(cid) or Decimal("0.00")

        customers_for_bal = [item.customer for item in items if item.customer is not None]
        balances_map = compute_customer_outstanding_balances_bulk(customers_for_bal)

    serialized_items: list[dict] = []
    for display_seq, item in enumerate(items, start=1):
        cust = item.customer
        if cust is None:
            continue

        eff_price = price_map.get(cust.id, Decimal("0.00"))
        morning_rec = deliveries_map.get((cust.id, "morning"))
        evening_rec = deliveries_map.get((cust.id, "evening"))
        comp = completions_map.get(cust.id)
        is_completed = bool(comp and comp.is_completed)

        in_service = cust.service_start_date <= route_date and (
            cust.service_end_date is None or cust.service_end_date >= route_date
        )
        outstanding = balances_map.get(cust.id, Decimal("0.00"))

        serialized_items.append(
            {
                "id": str(item.id),
                "position": item.position,
                "sequence_number": display_seq,
                "notes": item.notes,
                "is_completed": is_completed,
                "completed_at": format_business_iso(comp.completed_at) if (comp and comp.completed_at) else None,
                "completion_notes": comp.notes if comp else None,
                "customer": {
                    "id": str(cust.id),
                    "customer_code": cust.customer_code,
                    "full_name": cust.full_name,
                    "whatsapp_number": cust.whatsapp_number,
                    "alternate_phone": cust.alternate_phone,
                    "address": cust.address,
                    "area": cust.area,
                    "milk_type": cust.milk_type.to_dict() if cust.milk_type else None,
                    "regular_milk_quantity_litres": (
                        f"{Decimal(cust.regular_milk_quantity_litres).quantize(LITRE_PLACES):.3f}"
                        if cust.regular_milk_quantity_litres is not None
                        else None
                    ),
                    "regular_milk_quantity_ml": regular_quantity_to_ml(
                        cust.regular_milk_quantity_litres
                    ),
                    "current_price_per_litre": f"{eff_price:.2f}",
                    "morning_enabled": cust.morning_enabled,
                    "evening_enabled": cust.evening_enabled,
                    "is_active": cust.is_active,
                    "in_service_today": in_service and cust.is_active,
                    "outstanding_balance": f"{outstanding:.2f}",
                },
                "today_deliveries": {
                    "morning": _serialize_route_delivery(morning_rec),
                    "evening": _serialize_route_delivery(evening_rec),
                },
            }
        )

    run = db.session.scalar(
        sa.select(StaffDailyRouteRun).where(
            StaffDailyRouteRun.staff_id == staff.id,
            StaffDailyRouteRun.route_date == route_date,
        )
    )
    total_stops = len(serialized_items)
    completed_stops = sum(1 for row in serialized_items if row["is_completed"])
    pending_stops = max(0, total_stops - completed_stops)
    completion_pct = round((completed_stops / total_stops) * 100.0, 1) if total_stops > 0 else 0.0

    return {
        "staff_id": str(staff.id),
        "staff_name": staff.full_name,
        "assigned_area": staff.assigned_area,
        "can_record_payments": staff.can_record_payments,
        "route_date": route_date.isoformat(),
        "run": {
            "id": str(run.id) if run else None,
            "status": run.status if run else "not_started",
            "started_at": format_business_iso(run.started_at) if (run and run.started_at) else None,
            "completed_at": format_business_iso(run.completed_at) if (run and run.completed_at) else None,
        },
        "summary": {
            "total_stops": total_stops,
            "completed_stops": completed_stops,
            "pending_stops": pending_stops,
            "completion_percentage": completion_pct,
        },
        "session_summary": {
            "morning": _build_session_progress(serialized_items, "morning"),
            "evening": _build_session_progress(serialized_items, "evening"),
        },
        "items": serialized_items,
    }


def get_available_route_customers(staff: StaffProfile, search: str = "") -> list[dict]:
    """List authorized active customers assigned to this staff member with current route status."""
    stmt = (
        sa.select(Customer)
        .options(joinedload(Customer.milk_type))
        .join(
            StaffAssignment,
            sa.and_(
                StaffAssignment.customer_id == Customer.id,
                StaffAssignment.staff_id == staff.id,
                StaffAssignment.is_active.is_(True),
            ),
        )
        .where(
            Customer.is_deleted.is_(False),
            Customer.is_active.is_(True),
        )
        .order_by(Customer.full_name.asc())
    )
    if search:
        like = f"%{search}%"
        stmt = stmt.where(
            sa.or_(
                Customer.full_name.ilike(like),
                Customer.customer_code.ilike(like),
                Customer.whatsapp_number.ilike(like),
                Customer.address.ilike(like),
                Customer.area.ilike(like),
            )
        )

    customers = db.session.scalars(stmt).all()
    existing_items = db.session.scalars(
        sa.select(StaffDailyRouteItem).where(StaffDailyRouteItem.staff_id == staff.id)
    ).all()
    route_pos_by_customer = {item.customer_id: item.position for item in existing_items}

    today = business_today()
    cids = [c.id for c in customers]
    price_map: dict[uuid.UUID, Decimal] = {}
    if cids:
        price_rows = db.session.scalars(
            sa.select(MilkPriceHistory)
            .where(MilkPriceHistory.customer_id.in_(cids))
            .order_by(MilkPriceHistory.customer_id, MilkPriceHistory.effective_from.desc())
        ).all()
        cur_p: dict[uuid.UUID, Decimal] = {}
        fb_p: dict[uuid.UUID, Decimal] = {}
        for pr in price_rows:
            if pr.customer_id not in fb_p:
                fb_p[pr.customer_id] = quantize_money(pr.price_per_litre)
            if pr.effective_to is None and pr.customer_id not in cur_p:
                cur_p[pr.customer_id] = quantize_money(pr.price_per_litre)
            if (
                pr.customer_id not in price_map
                and pr.effective_from <= today
                and (pr.effective_to is None or pr.effective_to >= today)
            ):
                price_map[pr.customer_id] = quantize_money(pr.price_per_litre)
        for cid in cids:
            if cid not in price_map:
                price_map[cid] = cur_p.get(cid) or fb_p.get(cid) or Decimal("0.00")

    out: list[dict] = []
    for c in customers:
        eff_price = price_map.get(c.id, Decimal("0.00"))

        pos = route_pos_by_customer.get(c.id)
        out.append(
            {
                "id": str(c.id),
                "customer_code": c.customer_code,
                "full_name": c.full_name,
                "whatsapp_number": c.whatsapp_number,
                "address": c.address,
                "area": c.area,
                "milk_type": c.milk_type.to_dict() if c.milk_type else None,
                "regular_milk_quantity_litres": (
                    f"{Decimal(c.regular_milk_quantity_litres).quantize(LITRE_PLACES):.3f}"
                    if c.regular_milk_quantity_litres is not None
                    else None
                ),
                "current_price_per_litre": f"{eff_price:.2f}",
                "morning_enabled": c.morning_enabled,
                "evening_enabled": c.evening_enabled,
                "in_route": pos is not None,
                "route_position": pos,
            }
        )
    return out


def add_customer_to_staff_route(
    staff: StaffProfile,
    *,
    customer_id: uuid.UUID,
    position: int | None,
    notes: str | None,
    actor_user_id: uuid.UUID,
) -> dict:
    customer = db.session.get(Customer, customer_id)
    if customer is None or customer.is_deleted:
        raise LookupError("Customer not found.")

    if not staff_has_customer_access(staff, customer.id):
        raise PermissionError(
            "You can only add customers assigned to your account to your daily route."
        )

    existing_dup = db.session.scalar(
        sa.select(StaffDailyRouteItem).where(
            StaffDailyRouteItem.staff_id == staff.id,
            StaffDailyRouteItem.customer_id == customer.id,
        )
    )
    if existing_dup is not None:
        raise ValueError(
            f"{customer.full_name} is already in your daily route at position #{existing_dup.position}."
        )

    existing_items = list(
        db.session.scalars(
            sa.select(StaffDailyRouteItem)
            .where(StaffDailyRouteItem.staff_id == staff.id)
            .order_by(StaffDailyRouteItem.position.asc())
            .with_for_update()
        ).all()
    )

    target_pos = len(existing_items) + 1 if position is None else min(max(position, 1), len(existing_items) + 1)

    new_item = StaffDailyRouteItem(
        staff_id=staff.id,
        customer_id=customer.id,
        position=len(existing_items) + 10001,
        notes=(notes or "").strip() or None,
    )
    db.session.add(new_item)
    db.session.flush()

    updated_order = list(existing_items)
    updated_order.insert(target_pos - 1, new_item)
    _rebalance_positions(updated_order)

    record_audit_log(
        action="staff_route.item_added",
        entity_type="staff_daily_route_item",
        entity_id=str(new_item.id),
        actor_user_id=actor_user_id,
        actor_role="staff",
        after_state={
            "staff_id": str(staff.id),
            "customer_id": str(customer.id),
            "position": new_item.position,
        },
    )
    db.session.commit()
    return get_staff_daily_route(staff)


def remove_customer_from_staff_route(
    staff: StaffProfile,
    *,
    item_id: uuid.UUID,
    actor_user_id: uuid.UUID,
) -> dict:
    item = db.session.get(StaffDailyRouteItem, item_id)
    if item is None:
        raise LookupError("Route item not found.")
    if item.staff_id != staff.id:
        raise PermissionError("You do not have permission to modify another staff member's route.")

    removed_customer_id = str(item.customer_id)
    removed_pos = item.position
    db.session.delete(item)
    db.session.flush()

    remaining = list(
        db.session.scalars(
            sa.select(StaffDailyRouteItem)
            .where(StaffDailyRouteItem.staff_id == staff.id)
            .order_by(StaffDailyRouteItem.position.asc())
            .with_for_update()
        ).all()
    )
    _rebalance_positions(remaining)

    record_audit_log(
        action="staff_route.item_removed",
        entity_type="staff_daily_route_item",
        entity_id=str(item_id),
        actor_user_id=actor_user_id,
        actor_role="staff",
        before_state={
            "staff_id": str(staff.id),
            "customer_id": removed_customer_id,
            "position": removed_pos,
        },
    )
    db.session.commit()
    return get_staff_daily_route(staff)


def reorder_staff_route(
    staff: StaffProfile,
    *,
    item_ids: list[uuid.UUID],
    actor_user_id: uuid.UUID,
) -> dict:
    if len(set(item_ids)) != len(item_ids):
        raise ValueError("Duplicate route item IDs are not allowed.")

    existing_items = list(
        db.session.scalars(
            sa.select(StaffDailyRouteItem)
            .where(StaffDailyRouteItem.staff_id == staff.id)
            .order_by(StaffDailyRouteItem.position.asc())
            .with_for_update()
        ).all()
    )
    existing_by_id = {item.id: item for item in existing_items}

    foreign_or_missing = [iid for iid in item_ids if iid not in existing_by_id]
    if foreign_or_missing:
        # Distinguish cross-staff tampering attempt cleanly from missing IDs
        foreign = db.session.scalar(
            sa.select(StaffDailyRouteItem).where(
                StaffDailyRouteItem.id.in_(foreign_or_missing),
                StaffDailyRouteItem.staff_id != staff.id,
            )
        )
        if foreign is not None:
            raise PermissionError(
                "You do not have permission to reorder another staff member's route."
            )
        raise ValueError("One or more route items do not belong to your current route.")

    if len(item_ids) != len(existing_items):
        raise ValueError("Reordered list must include all items currently in your route.")

    previous_order = [str(item.customer_id) for item in existing_items]
    reordered = [existing_by_id[iid] for iid in item_ids]
    _rebalance_positions(reordered)

    record_audit_log(
        action="staff_route.reordered",
        entity_type="staff_profile",
        entity_id=str(staff.id),
        actor_user_id=actor_user_id,
        actor_role="staff",
        before_state={"customer_order": previous_order},
        after_state={"customer_order": [str(item.customer_id) for item in reordered]},
    )
    db.session.commit()
    return get_staff_daily_route(staff)


def _get_or_create_daily_run(staff: StaffProfile, route_date: date) -> tuple[StaffDailyRouteRun, bool]:
    existing = db.session.scalar(
        sa.select(StaffDailyRouteRun).where(
            StaffDailyRouteRun.staff_id == staff.id,
            StaffDailyRouteRun.route_date == route_date,
        )
    )
    if existing is not None:
        return existing, False

    run = StaffDailyRouteRun(
        staff_id=staff.id,
        route_date=route_date,
        status="in_progress",
        started_at=utc_now(),
    )
    db.session.add(run)
    db.session.flush()
    return run, True


def _recompute_run_status(staff: StaffProfile, run: StaffDailyRouteRun) -> None:
    items = _load_authorized_route_items(staff.id)
    if not items:
        run.status = "in_progress"
        run.completed_at = None
        return

    cust_ids = [item.customer_id for item in items]
    completed_count = db.session.scalar(
        sa.select(sa.func.count(StaffDailyRouteCompletion.id)).where(
            StaffDailyRouteCompletion.staff_id == staff.id,
            StaffDailyRouteCompletion.route_date == run.route_date,
            StaffDailyRouteCompletion.customer_id.in_(cust_ids),
            StaffDailyRouteCompletion.is_completed.is_(True),
        )
    ) or 0

    if completed_count >= len(items):
        run.status = "completed"
        if run.completed_at is None:
            run.completed_at = utc_now()
    else:
        run.status = "in_progress"
        run.completed_at = None


def start_staff_route_run(
    staff: StaffProfile,
    *,
    route_date: date | None,
    actor_user_id: uuid.UUID,
) -> dict:
    target_date = route_date or business_today()
    run, created = _get_or_create_daily_run(staff, target_date)
    if run.started_at is None:
        run.started_at = utc_now()
    _recompute_run_status(staff, run)

    if created:
        record_audit_log(
            action="staff_route.started",
            entity_type="staff_daily_route_run",
            entity_id=str(run.id),
            actor_user_id=actor_user_id,
            actor_role="staff",
            after_state={"route_date": target_date.isoformat(), "status": run.status},
        )
    db.session.commit()
    return get_staff_daily_route(staff, target_date)


def set_route_customer_completion(
    staff: StaffProfile,
    *,
    customer_id: uuid.UUID,
    route_date: date | None,
    is_completed: bool,
    notes: str | None,
    actor_user_id: uuid.UUID,
) -> dict:
    target_date = route_date or business_today()
    customer = db.session.get(Customer, customer_id)
    if customer is None or customer.is_deleted:
        raise LookupError("Customer not found.")

    if not staff_has_customer_access(staff, customer.id):
        raise PermissionError(
            "You can only update completion status for customers assigned to your account."
        )

    route_item = db.session.scalar(
        sa.select(StaffDailyRouteItem).where(
            StaffDailyRouteItem.staff_id == staff.id,
            StaffDailyRouteItem.customer_id == customer.id,
        )
    )
    if route_item is None:
        raise ValueError("This customer is not in your saved daily route.")

    run, _ = _get_or_create_daily_run(staff, target_date)
    comp = db.session.scalar(
        sa.select(StaffDailyRouteCompletion).where(
            StaffDailyRouteCompletion.staff_id == staff.id,
            StaffDailyRouteCompletion.customer_id == customer.id,
            StaffDailyRouteCompletion.route_date == target_date,
        )
    )
    now = utc_now()
    if comp is None:
        comp = StaffDailyRouteCompletion(
            staff_id=staff.id,
            customer_id=customer.id,
            route_date=target_date,
            is_completed=is_completed,
            completed_at=now if is_completed else None,
            completed_by_user_id=actor_user_id if is_completed else None,
            notes=(notes or "").strip() or None,
        )
        db.session.add(comp)
    else:
        comp.is_completed = is_completed
        comp.completed_at = now if is_completed else None
        comp.completed_by_user_id = actor_user_id if is_completed else None
        if notes is not None:
            comp.notes = notes.strip() or None

    db.session.flush()
    _recompute_run_status(staff, run)

    record_audit_log(
        action="staff_route.stop_completion_updated",
        entity_type="staff_daily_route_completion",
        entity_id=str(comp.id),
        actor_user_id=actor_user_id,
        actor_role="staff",
        after_state={
            "route_date": target_date.isoformat(),
            "customer_id": str(customer.id),
            "is_completed": is_completed,
        },
    )
    db.session.commit()
    return get_staff_daily_route(staff, target_date)


def record_staff_route_delivery(
    staff: StaffProfile,
    *,
    customer_id: uuid.UUID,
    delivery_date: date | None,
    session: str,
    entry_type: str,
    quantity_litres: Decimal | None,
    quantity_ml: int | None,
    notes: str | None,
    actor_user_id: uuid.UUID,
) -> dict:
    target_date = delivery_date or business_today()
    customer = db.session.get(Customer, customer_id)
    if customer is None or customer.is_deleted:
        raise LookupError("Customer not found.")

    if not staff_has_customer_access(staff, customer.id):
        raise PermissionError(
            "You can only record deliveries for customers assigned to your account."
        )

    if entry_type == "REGULAR":
        reg_ml = regular_quantity_to_ml(customer.regular_milk_quantity_litres)
        if reg_ml is None or reg_ml <= 0:
            raise ValueError(
                "Regular milk quantity is not configured for this customer. Please ask Admin to configure it."
            )
        resolved_status = "delivered"
        resolved_ml = reg_ml
    elif entry_type == "ADD":
        if quantity_litres is not None:
            resolved_ml = int(
                (Decimal(quantity_litres) * Decimal(1000)).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )
        elif quantity_ml is not None:
            resolved_ml = int(quantity_ml)
        else:
            raise ValueError("Enter a positive quantity in liters for ADD delivery.")
        if resolved_ml <= 0:
            raise ValueError("Delivery quantity must be greater than 0.")
        resolved_status = "delivered"
    elif entry_type == "NOT_TAKEN":
        resolved_status = "not_taken"
        resolved_ml = 0
    else:
        raise ValueError("Invalid entry_type. Must be REGULAR, ADD, or NOT_TAKEN.")

    record = _create_consumption_row(
        customer=customer,
        delivery_date=target_date,
        session=session,
        status=resolved_status,
        quantity_ml=resolved_ml,
        actor_user_id=actor_user_id,
        staff_profile=staff,
        notes=notes,
        entry_type=entry_type,
    )
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise ValueError(
            f"Duplicate entry: {session} delivery on {target_date.isoformat()} "
            f"already recorded for '{customer.full_name}'."
        ) from exc

    record_audit_log(
        action="delivery.recorded",
        entity_type="daily_consumption",
        entity_id=str(record.id),
        actor_user_id=actor_user_id,
        actor_role="staff",
        after_state={
            "customer_id": str(record.customer_id),
            "delivery_date": record.delivery_date.isoformat(),
            "session": record.session,
            "entry_type": record.entry_type,
            "status": record.status,
            "quantity_ml": record.quantity_ml,
            "price": f"{record.applicable_price_per_litre:.2f}",
            "amount": f"{record.amount:.2f}" if record.amount is not None else None,
        },
    )
    db.session.commit()
    return {
        "delivery": serialize_delivery(record),
        "route": get_staff_daily_route(staff, target_date),
    }
