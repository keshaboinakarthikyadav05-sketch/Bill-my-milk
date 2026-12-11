from datetime import date
import uuid
import sqlalchemy as sa
from flask import Blueprint, g, request
from sqlalchemy.orm import joinedload
from extensions import db
from app.models.dairy import Customer, StaffAssignment, StaffProfile
from app.models.delivery import DailyConsumption
from app.permissions.decorators import get_current_staff_profile, role_required
from app.schemas import validate_payload
from app.schemas.auth import AdminResetPasswordSchema
from app.schemas.staff import (
    StaffAssignCustomersSchema,
    StaffCreateSchema,
    StaffRouteAddItemSchema,
    StaffRouteCompletionSchema,
    StaffRouteDeliverySchema,
    StaffRouteReorderSchema,
    StaffRouteStartSchema,
    StaffUpdateSchema,
)
from app.services.customer_service import serialize_customer, serialize_customers_bulk
from app.services.delivery_service import serialize_deliveries_bulk
from app.services.staff_route_service import (
    add_customer_to_staff_route,
    get_available_route_customers,
    get_staff_daily_route,
    record_staff_route_delivery,
    remove_customer_from_staff_route,
    reorder_staff_route,
    set_route_customer_completion,
    start_staff_route_run,
)
from app.services.staff_service import (
    assign_customers_to_staff,
    create_staff,
    get_bulk_staff_daily_stats,
    get_staff_daily_stats,
    reset_staff_password,
    update_staff,
)
from app.utils.responses import error_response, paginate_query, success_response
from app.utils.timezone import business_today

staff_bp = Blueprint("staff", __name__, url_prefix="/api/v1/staff")
assignments_bp = Blueprint("assignments", __name__, url_prefix="/api/v1/assignments")
staff_portal_bp = Blueprint("staff_portal", __name__, url_prefix="/api/v1/staff-portal")


@staff_bp.get("")
@role_required("admin")
def list_staff():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)
    status = request.args.get("status", "all").lower()
    search = (request.args.get("q") or "").strip()

    query = db.session.query(StaffProfile).options(joinedload(StaffProfile.user))
    if status == "active":
        query = query.filter(StaffProfile.is_active.is_(True))
    elif status == "inactive":
        query = query.filter(StaffProfile.is_active.is_(False))

    if search:
        like = f"%{search}%"
        query = query.filter(
            sa.or_(
                StaffProfile.full_name.ilike(like),
                StaffProfile.phone.ilike(like),
                StaffProfile.assigned_area.ilike(like),
            )
        )

    query = query.order_by(StaffProfile.full_name.asc())
    items, meta = paginate_query(query, page=page, per_page=per_page)
    include_stats = request.args.get("include_stats", "true").lower() == "true"
    stats_by_staff: dict[str, dict] = {}
    if include_stats and items:
        today = business_today()
        stats_by_staff = {
            row["staff_id"]: row for row in get_bulk_staff_daily_stats(items, today)
        }
    data = []
    for s in items:
        d = s.to_dict()
        if include_stats:
            d["today_stats"] = stats_by_staff.get(str(s.id))
        data.append(d)
    return success_response(data=data, meta=meta)


@staff_bp.post("")
@role_required("admin")
def create_staff_route():
    data = validate_payload(StaffCreateSchema, request.get_json(silent=True))
    try:
        staff, temp_password = create_staff(data, g.current_user.id)
    except ValueError as exc:
        return error_response(str(exc), 422, "VALIDATION_ERROR")

    return success_response(
        data={
            "staff": staff.to_dict(),
            "temporary_password": temp_password,
            "must_change_password": True,
        },
        message="Staff member created successfully.",
        status_code=201,
    )


@staff_bp.get("/<staff_id>")
@role_required("admin")
def get_staff_route(staff_id: str):
    try:
        sid = uuid.UUID(staff_id)
    except ValueError:
        return error_response("Invalid staff ID.", 422, "INVALID_UUID")
    staff = db.session.get(StaffProfile, sid)
    if staff is None:
        return error_response("Staff member not found.", 404, "NOT_FOUND")

    assigned = db.session.scalars(
        sa.select(Customer)
        .join(StaffAssignment, StaffAssignment.customer_id == Customer.id)
        .where(
            StaffAssignment.staff_id == staff.id,
            StaffAssignment.is_active.is_(True),
            Customer.is_deleted.is_(False),
        )
        .order_by(Customer.full_name.asc())
    ).all()

    data = staff.to_dict()
    data["today_stats"] = get_staff_daily_stats(staff, business_today())
    data["assigned_customers"] = serialize_customers_bulk(assigned, include_balance=False)
    return success_response(data=data)


@staff_bp.patch("/<staff_id>")
@role_required("admin")
def update_staff_route(staff_id: str):
    try:
        sid = uuid.UUID(staff_id)
    except ValueError:
        return error_response("Invalid staff ID.", 422, "INVALID_UUID")
    staff = db.session.get(StaffProfile, sid)
    if staff is None:
        return error_response("Staff member not found.", 404, "NOT_FOUND")

    data = validate_payload(StaffUpdateSchema, request.get_json(silent=True))
    try:
        updated = update_staff(staff, data, g.current_user.id)
    except ValueError as exc:
        return error_response(str(exc), 422, "VALIDATION_ERROR")
    return success_response(data=updated.to_dict(), message="Staff updated successfully.")


@staff_bp.post("/<staff_id>/reset-password")
@role_required("admin")
def reset_staff_password_route(staff_id: str):
    try:
        sid = uuid.UUID(staff_id)
    except ValueError:
        return error_response("Invalid staff ID.", 422, "INVALID_UUID")
    staff = db.session.get(StaffProfile, sid)
    if staff is None:
        return error_response("Staff member not found.", 404, "NOT_FOUND")

    data = validate_payload(AdminResetPasswordSchema, request.get_json(silent=True) or {})
    try:
        temp_pw = reset_staff_password(
            staff,
            g.current_user.id,
            new_password=data.get("new_password"),
            require_change_on_login=data.get("require_change_on_login", True),
        )
    except ValueError as exc:
        return error_response(str(exc), 422, "VALIDATION_ERROR")

    return success_response(
        data={"temporary_password": temp_pw},
        message="Staff password reset successfully.",
    )


@staff_bp.get("/<staff_id>/reports")
@role_required("admin")
def staff_monthly_report(staff_id: str):
    try:
        sid = uuid.UUID(staff_id)
    except ValueError:
        return error_response("Invalid staff ID.", 422, "INVALID_UUID")
    staff = db.session.get(StaffProfile, sid)
    if staff is None:
        return error_response("Staff member not found.", 404, "NOT_FOUND")

    today = business_today()
    year = request.args.get("year", today.year, type=int)
    month = request.args.get("month", today.month, type=int)
    if not (1 <= month <= 12):
        return error_response("Month must be between 1 and 12.", 422, "INVALID_MONTH")

    import calendar
    _, last_day = calendar.monthrange(year, month)
    start_d = date(year, month, 1)
    end_d = date(year, month, last_day)

    agg = db.session.execute(
        sa.select(
            sa.func.count(DailyConsumption.id),
            sa.func.coalesce(
                sa.func.sum(sa.case((DailyConsumption.status == "not_taken", 1), else_=0)), 0
            ),
            sa.func.coalesce(
                sa.func.sum(sa.case((DailyConsumption.is_corrected.is_(True), 1), else_=0)), 0
            ),
            sa.func.coalesce(sa.func.sum(DailyConsumption.quantity_ml), 0),
        ).where(
            DailyConsumption.staff_id == staff.id,
            DailyConsumption.delivery_date >= start_d,
            DailyConsumption.delivery_date <= end_d,
        )
    ).first()
    total_entries = int(agg[0] or 0) if agg else 0
    not_taken_count = int(agg[1] or 0) if agg else 0
    corrected_count = int(agg[2] or 0) if agg else 0
    total_ml = int(agg[3] or 0) if agg else 0

    records = db.session.scalars(
        sa.select(DailyConsumption)
        .where(
            DailyConsumption.staff_id == staff.id,
            DailyConsumption.delivery_date >= start_d,
            DailyConsumption.delivery_date <= end_d,
        )
        .order_by(DailyConsumption.delivery_date.desc(), DailyConsumption.session.asc())
        .limit(200)
    ).all()

    return success_response(
        data={
            "staff": staff.to_dict(),
            "year": year,
            "month": month,
            "total_entries": total_entries,
            "not_taken_entries": not_taken_count,
            "corrected_entries": corrected_count,
            "total_ml": total_ml,
            "total_litres": f"{total_ml / 1000:.3f}",
            "deliveries": serialize_deliveries_bulk(records),
        }
    )


@assignments_bp.get("")
@role_required("admin")
def list_assignments():
    active_only = request.args.get("active_only", "true").lower() == "true"
    stmt = (
        sa.select(StaffAssignment)
        .options(joinedload(StaffAssignment.customer), joinedload(StaffAssignment.staff))
        .order_by(StaffAssignment.created_at.desc())
    )
    if active_only:
        stmt = stmt.where(StaffAssignment.is_active.is_(True))
    rows = db.session.scalars(stmt).all()
    return success_response(
        data=[
            {
                "id": str(a.id),
                "customer_id": str(a.customer_id),
                "customer_name": a.customer.full_name if a.customer else None,
                "customer_area": a.customer.area if a.customer else None,
                "staff_id": str(a.staff_id),
                "staff_name": a.staff.full_name if a.staff else None,
                "effective_from": a.effective_from.isoformat(),
                "effective_to": a.effective_to.isoformat() if a.effective_to else None,
                "is_active": a.is_active,
                "notes": a.notes,
            }
            for a in rows
        ]
    )


@assignments_bp.post("")
@role_required("admin")
def assign_customers_route():
    data = validate_payload(StaffAssignCustomersSchema, request.get_json(silent=True))
    staff = db.session.get(StaffProfile, data["staff_id"])
    if staff is None:
        return error_response("Staff member not found.", 404, "NOT_FOUND")

    try:
        assignments = assign_customers_to_staff(
            staff=staff,
            customer_ids=data["customer_ids"],
            actor_user_id=g.current_user.id,
            effective_from=data.get("effective_from"),
            notes=data.get("notes"),
        )
    except ValueError as exc:
        db.session.rollback()
        return error_response(str(exc), 422, "VALIDATION_ERROR")

    return success_response(
        data={"assigned_count": len(assignments), "staff_id": str(staff.id)},
        message=f"Assigned {len(assignments)} customer(s) to {staff.full_name}.",
    )


@staff_portal_bp.get("/dashboard")
@role_required("staff")
def staff_dashboard():
    staff_profile = get_current_staff_profile(g.current_user)
    if staff_profile is None:
        return error_response("Staff profile not found.", 404, "STAFF_NOT_FOUND")

    date_str = request.args.get("date")
    try:
        target_date = date.fromisoformat(date_str) if date_str else business_today()
    except ValueError:
        return error_response("Invalid date format. Use YYYY-MM-DD.", 422, "INVALID_DATE")

    stats = get_staff_daily_stats(staff_profile, target_date)
    stats["can_record_payments"] = staff_profile.can_record_payments
    return success_response(data=stats)


def _require_own_staff_profile():
    staff_profile = get_current_staff_profile(g.current_user)
    if staff_profile is None:
        return None, error_response("Staff profile not found.", 404, "STAFF_NOT_FOUND")
    supplied_staff_id = request.args.get("staff_id")
    if supplied_staff_id and supplied_staff_id.strip() != str(staff_profile.id):
        return None, error_response(
            "You can only access or modify your own daily route.",
            403,
            "FORBIDDEN",
        )
    return staff_profile, None


@staff_portal_bp.get("/route")
@role_required("staff")
def get_my_daily_route():
    staff_profile, err = _require_own_staff_profile()
    if err is not None:
        return err

    date_str = request.args.get("date")
    try:
        target_date = date.fromisoformat(date_str) if date_str else business_today()
    except ValueError:
        return error_response("Invalid date format. Use YYYY-MM-DD.", 422, "INVALID_DATE")

    return success_response(data=get_staff_daily_route(staff_profile, target_date))


@staff_portal_bp.get("/route/available-customers")
@role_required("staff")
def list_my_route_available_customers():
    staff_profile, err = _require_own_staff_profile()
    if err is not None:
        return err

    search = (request.args.get("q") or "").strip()
    return success_response(data=get_available_route_customers(staff_profile, search=search))


@staff_portal_bp.post("/route/items")
@role_required("staff")
def add_my_route_item():
    staff_profile, err = _require_own_staff_profile()
    if err is not None:
        return err

    raw = request.get_json(silent=True)
    if isinstance(raw, dict) and raw.get("staff_id") and str(raw.get("staff_id")) != str(staff_profile.id):
        return error_response(
            "You can only access or modify your own daily route.", 403, "FORBIDDEN"
        )
    data = validate_payload(StaffRouteAddItemSchema, raw)
    try:
        route_data = add_customer_to_staff_route(
            staff_profile,
            customer_id=data["customer_id"],
            position=data.get("position"),
            notes=data.get("notes"),
            actor_user_id=g.current_user.id,
        )
    except LookupError as exc:
        db.session.rollback()
        return error_response(str(exc), 404, "NOT_FOUND")
    except PermissionError as exc:
        db.session.rollback()
        return error_response(str(exc), 403, "FORBIDDEN")
    except ValueError as exc:
        db.session.rollback()
        return error_response(str(exc), 409, "ROUTE_DUPLICATE_CUSTOMER")

    return success_response(
        data=route_data,
        message="Customer added to your daily route.",
        status_code=201,
    )


@staff_portal_bp.delete("/route/items/<item_id>")
@role_required("staff")
def delete_my_route_item(item_id: str):
    staff_profile, err = _require_own_staff_profile()
    if err is not None:
        return err

    try:
        item_uuid = uuid.UUID(item_id)
    except ValueError:
        return error_response("Invalid route item ID.", 422, "INVALID_UUID")

    try:
        route_data = remove_customer_from_staff_route(
            staff_profile,
            item_id=item_uuid,
            actor_user_id=g.current_user.id,
        )
    except LookupError as exc:
        db.session.rollback()
        return error_response(str(exc), 404, "NOT_FOUND")
    except PermissionError as exc:
        db.session.rollback()
        return error_response(str(exc), 403, "FORBIDDEN")

    return success_response(
        data=route_data,
        message="Customer removed from your daily route. Customer account and history remain intact.",
    )


@staff_portal_bp.put("/route/reorder")
@role_required("staff")
def reorder_my_route():
    staff_profile, err = _require_own_staff_profile()
    if err is not None:
        return err

    raw = request.get_json(silent=True)
    if isinstance(raw, dict) and raw.get("staff_id") and str(raw.get("staff_id")) != str(staff_profile.id):
        return error_response(
            "You can only access or modify your own daily route.", 403, "FORBIDDEN"
        )
    data = validate_payload(StaffRouteReorderSchema, raw)
    try:
        route_data = reorder_staff_route(
            staff_profile,
            item_ids=data["item_ids"],
            actor_user_id=g.current_user.id,
        )
    except PermissionError as exc:
        db.session.rollback()
        return error_response(str(exc), 403, "FORBIDDEN")
    except ValueError as exc:
        db.session.rollback()
        return error_response(str(exc), 422, "VALIDATION_ERROR")

    return success_response(data=route_data, message="Daily route order saved.")


@staff_portal_bp.post("/route/start")
@role_required("staff")
def start_my_daily_route():
    staff_profile, err = _require_own_staff_profile()
    if err is not None:
        return err

    raw = request.get_json(silent=True) or {}
    if isinstance(raw, dict) and raw.get("staff_id") and str(raw.get("staff_id")) != str(staff_profile.id):
        return error_response(
            "You can only access or modify your own daily route.", 403, "FORBIDDEN"
        )
    data = validate_payload(StaffRouteStartSchema, raw)
    route_data = start_staff_route_run(
        staff_profile,
        route_date=data.get("date"),
        actor_user_id=g.current_user.id,
    )
    return success_response(data=route_data, message="Daily route started.")


@staff_portal_bp.post("/route/completions")
@role_required("staff")
def toggle_my_route_completion():
    staff_profile, err = _require_own_staff_profile()
    if err is not None:
        return err

    raw = request.get_json(silent=True)
    if isinstance(raw, dict) and raw.get("staff_id") and str(raw.get("staff_id")) != str(staff_profile.id):
        return error_response(
            "You can only access or modify your own daily route.", 403, "FORBIDDEN"
        )
    data = validate_payload(StaffRouteCompletionSchema, raw)
    try:
        route_data = set_route_customer_completion(
            staff_profile,
            customer_id=data["customer_id"],
            route_date=data.get("date"),
            is_completed=data["is_completed"],
            notes=data.get("notes"),
            actor_user_id=g.current_user.id,
        )
    except LookupError as exc:
        db.session.rollback()
        return error_response(str(exc), 404, "NOT_FOUND")
    except PermissionError as exc:
        db.session.rollback()
        return error_response(str(exc), 403, "FORBIDDEN")
    except ValueError as exc:
        db.session.rollback()
        return error_response(str(exc), 422, "VALIDATION_ERROR")

    return success_response(
        data=route_data,
        message=(
            "Stop marked as completed." if data["is_completed"] else "Stop marked as pending."
        ),
    )


@staff_portal_bp.post("/route/deliveries")
@role_required("staff")
def save_my_route_delivery():
    staff_profile, err = _require_own_staff_profile()
    if err is not None:
        return err

    raw = request.get_json(silent=True)
    if isinstance(raw, dict) and raw.get("staff_id") and str(raw.get("staff_id")) != str(staff_profile.id):
        return error_response(
            "You can only record deliveries for your own daily route.", 403, "FORBIDDEN"
        )

    data = validate_payload(StaffRouteDeliverySchema, raw)
    try:
        result = record_staff_route_delivery(
            staff_profile,
            customer_id=data["customer_id"],
            delivery_date=data.get("delivery_date"),
            session=data["session"],
            entry_type=data["entry_type"],
            quantity_litres=data.get("quantity_litres"),
            quantity_ml=data.get("quantity_ml"),
            notes=data.get("notes"),
            actor_user_id=g.current_user.id,
        )
    except LookupError as exc:
        db.session.rollback()
        return error_response(str(exc), 404, "NOT_FOUND")
    except PermissionError as exc:
        db.session.rollback()
        return error_response(str(exc), 403, "FORBIDDEN")
    except ValueError as exc:
        db.session.rollback()
        msg = str(exc)
        if "Duplicate" in msg:
            code = "DUPLICATE_DELIVERY"
            status = 409
        elif "not configured" in msg.lower():
            code = "REGULAR_QUANTITY_NOT_CONFIGURED"
            status = 422
        else:
            code = "VALIDATION_ERROR"
            status = 422
        return error_response(msg, status, code)

    return success_response(
        data=result,
        message="Saved",
        status_code=201,
    )
