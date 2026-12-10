from datetime import date
import uuid
import sqlalchemy as sa
from flask import Blueprint, g, request
from extensions import db
from app.models.dairy import Customer, StaffAssignment
from app.models.delivery import DailyConsumption
from app.models.integration import AuditLog
from app.permissions.decorators import get_current_staff_profile, role_required
from app.schemas import validate_payload
from app.schemas.delivery import (
    AdminCorrectionSchema,
    BulkDeliverySchema,
    DeliveryEntrySchema,
)
from app.services.customer_service import serialize_customers_bulk
from app.services.delivery_service import (
    admin_correct_delivery,
    get_pending_deliveries,
    record_bulk_deliveries,
    record_single_delivery,
    serialize_deliveries_bulk,
    serialize_delivery,
)
from app.utils.responses import error_response, paginate_query, success_response
from app.utils.timezone import business_today

deliveries_bp = Blueprint("deliveries", __name__, url_prefix="/api/v1/deliveries")


@deliveries_bp.get("")
@role_required("admin", "staff")
def list_deliveries():
    user = g.current_user
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 30, type=int)
    date_str = request.args.get("date")
    date_from_str = request.args.get("date_from")
    date_to_str = request.args.get("date_to")
    session = request.args.get("session")
    status = request.args.get("status")
    customer_id = request.args.get("customer_id")
    staff_id = request.args.get("staff_id")
    corrected_only = request.args.get("corrected_only", "false").lower() == "true"

    query = db.session.query(DailyConsumption)

    if user.role == "staff":
        staff_profile = get_current_staff_profile(user)
        if staff_profile is None:
            return error_response("Staff profile not found.", 404, "STAFF_NOT_FOUND")
        assigned_subq = sa.select(StaffAssignment.customer_id).where(
            StaffAssignment.staff_id == staff_profile.id,
            StaffAssignment.is_active.is_(True),
        )
        query = query.filter(DailyConsumption.customer_id.in_(assigned_subq))
    elif staff_id:
        try:
            query = query.filter(DailyConsumption.staff_id == uuid.UUID(staff_id))
        except ValueError:
            return error_response("Invalid staff_id filter.", 422, "INVALID_UUID")

    if customer_id:
        try:
            query = query.filter(DailyConsumption.customer_id == uuid.UUID(customer_id))
        except ValueError:
            return error_response("Invalid customer_id filter.", 422, "INVALID_UUID")

    try:
        if date_str:
            query = query.filter(
                DailyConsumption.delivery_date == date.fromisoformat(date_str)
            )
        if date_from_str:
            query = query.filter(
                DailyConsumption.delivery_date >= date.fromisoformat(date_from_str)
            )
        if date_to_str:
            query = query.filter(
                DailyConsumption.delivery_date <= date.fromisoformat(date_to_str)
            )
    except ValueError:
        return error_response("Invalid date format. Use YYYY-MM-DD.", 422, "INVALID_DATE")

    if session in ("morning", "evening"):
        query = query.filter(DailyConsumption.session == session)
    if status in ("delivered", "not_taken"):
        query = query.filter(DailyConsumption.status == status)
    if corrected_only:
        query = query.filter(DailyConsumption.is_corrected.is_(True))

    query = query.order_by(
        DailyConsumption.delivery_date.desc(), DailyConsumption.created_at.desc()
    )
    items, meta = paginate_query(query, page=page, per_page=per_page)
    return success_response(data=serialize_deliveries_bulk(items), meta=meta)


@deliveries_bp.get("/pending")
@role_required("admin", "staff")
def pending_deliveries():
    user = g.current_user
    date_str = request.args.get("date")
    session = request.args.get("session", "morning").lower()
    if session not in ("morning", "evening"):
        return error_response("Session must be 'morning' or 'evening'.", 422, "INVALID_SESSION")

    try:
        target_date = date.fromisoformat(date_str) if date_str else business_today()
    except ValueError:
        return error_response("Invalid date format. Use YYYY-MM-DD.", 422, "INVALID_DATE")

    staff_profile = None
    if user.role == "staff":
        staff_profile = get_current_staff_profile(user)
        if staff_profile is None:
            return error_response("Staff profile not found.", 404, "STAFF_NOT_FOUND")

    pending = get_pending_deliveries(target_date, session, staff_profile=staff_profile)
    return success_response(
        data={
            "date": target_date.isoformat(),
            "session": session,
            "pending_count": len(pending),
            "customers": serialize_customers_bulk(
                pending, include_balance=False, target_date=target_date
            ),
        }
    )


@deliveries_bp.get("/daily-summary")
@role_required("admin", "staff")
def daily_summary():
    user = g.current_user
    date_str = request.args.get("date")
    try:
        target_date = date.fromisoformat(date_str) if date_str else business_today()
    except ValueError:
        return error_response("Invalid date format. Use YYYY-MM-DD.", 422, "INVALID_DATE")

    stmt = sa.select(
        DailyConsumption.session,
        sa.func.count(DailyConsumption.id),
        sa.func.coalesce(
            sa.func.sum(sa.case((DailyConsumption.status == "not_taken", 1), else_=0)), 0
        ),
        sa.func.coalesce(sa.func.sum(DailyConsumption.quantity_ml), 0),
    ).where(DailyConsumption.delivery_date == target_date)
    if user.role == "staff":
        staff_profile = get_current_staff_profile(user)
        if staff_profile is None:
            return error_response("Staff profile not found.", 404, "STAFF_NOT_FOUND")
        assigned_subq = sa.select(StaffAssignment.customer_id).where(
            StaffAssignment.staff_id == staff_profile.id,
            StaffAssignment.is_active.is_(True),
        )
        stmt = stmt.where(DailyConsumption.customer_id.in_(assigned_subq))

    rows = db.session.execute(stmt.group_by(DailyConsumption.session)).all()
    entries_count = sum(int(cnt or 0) for _, cnt, _, _ in rows)
    not_taken_count = sum(int(nt or 0) for _, _, nt, _ in rows)
    ml_by_sess = {sess: int(ml or 0) for sess, _, _, ml in rows}
    morning_ml = ml_by_sess.get("morning", 0)
    evening_ml = ml_by_sess.get("evening", 0)
    return success_response(
        data={
            "date": target_date.isoformat(),
            "entries_count": entries_count,
            "not_taken_count": not_taken_count,
            "morning_ml": morning_ml,
            "morning_litres": f"{morning_ml / 1000:.3f}",
            "evening_ml": evening_ml,
            "evening_litres": f"{evening_ml / 1000:.3f}",
            "total_ml": morning_ml + evening_ml,
            "total_litres": f"{(morning_ml + evening_ml) / 1000:.3f}",
        }
    )


@deliveries_bp.post("")
@role_required("admin", "staff")
def create_delivery():
    data = validate_payload(DeliveryEntrySchema, request.get_json(silent=True))
    user = g.current_user
    staff_profile = get_current_staff_profile(user) if user.role == "staff" else None
    if user.role == "staff" and staff_profile is None:
        return error_response("Staff profile not found.", 404, "STAFF_NOT_FOUND")

    try:
        record = record_single_delivery(
            data, actor_user_id=user.id, staff_profile=staff_profile
        )
    except PermissionError as exc:
        return error_response(str(exc), 403, "FORBIDDEN")
    except ValueError as exc:
        msg = str(exc)
        code = "DUPLICATE_DELIVERY" if "Duplicate" in msg else "VALIDATION_ERROR"
        status = 409 if code == "DUPLICATE_DELIVERY" else 422
        return error_response(msg, status, code)

    return success_response(
        data=serialize_delivery(record),
        message="Delivery recorded successfully.",
        status_code=201,
    )


@deliveries_bp.post("/bulk")
@role_required("admin", "staff")
def create_bulk_deliveries():
    data = validate_payload(BulkDeliverySchema, request.get_json(silent=True))
    user = g.current_user
    staff_profile = get_current_staff_profile(user) if user.role == "staff" else None
    if user.role == "staff" and staff_profile is None:
        return error_response("Staff profile not found.", 404, "STAFF_NOT_FOUND")

    try:
        records = record_bulk_deliveries(
            data, actor_user_id=user.id, staff_profile=staff_profile
        )
    except PermissionError as exc:
        return error_response(str(exc), 403, "FORBIDDEN")
    except ValueError as exc:
        msg = str(exc)
        status = 409 if ("Duplicate" in msg or "already exist" in msg) else 422
        return error_response(msg, status, "BULK_VALIDATION_ERROR")

    return success_response(
        data={
            "saved_count": len(records),
            "deliveries": [serialize_delivery(r) for r in records],
        },
        message=f"Saved {len(records)} delivery record(s).",
        status_code=201,
    )


@deliveries_bp.patch("/<delivery_id>/correct")
@role_required("admin")
def correct_delivery_route(delivery_id: str):
    try:
        did = uuid.UUID(delivery_id)
    except ValueError:
        return error_response("Invalid delivery ID.", 422, "INVALID_UUID")

    record = db.session.get(DailyConsumption, did)
    if record is None:
        return error_response("Delivery record not found.", 404, "NOT_FOUND")

    data = validate_payload(AdminCorrectionSchema, request.get_json(silent=True))
    updated = admin_correct_delivery(
        record,
        status=data["status"],
        quantity_ml=data["quantity_ml"],
        reason=data["reason"],
        actor_user_id=g.current_user.id,
        notes=data.get("notes"),
    )
    return success_response(
        data=serialize_delivery(updated),
        message="Delivery record corrected and logged in audit history.",
    )


@deliveries_bp.get("/<delivery_id>/audit")
@role_required("admin")
def delivery_audit_history(delivery_id: str):
    try:
        did = uuid.UUID(delivery_id)
    except ValueError:
        return error_response("Invalid delivery ID.", 422, "INVALID_UUID")

    record = db.session.get(DailyConsumption, did)
    if record is None:
        return error_response("Delivery record not found.", 404, "NOT_FOUND")

    logs = db.session.scalars(
        sa.select(AuditLog)
        .where(
            AuditLog.entity_type == "daily_consumption",
            AuditLog.entity_id == str(record.id),
        )
        .order_by(AuditLog.created_at.desc())
    ).all()

    return success_response(
        data={
            "delivery": serialize_delivery(record),
            "history": [
                {
                    "id": str(l.id),
                    "action": l.action,
                    "actor_user_id": str(l.actor_user_id) if l.actor_user_id else None,
                    "actor_role": l.actor_role,
                    "reason": l.reason,
                    "before_state": l.before_state,
                    "after_state": l.after_state,
                    "created_at": l.created_at.isoformat() if l.created_at else None,
                }
                for l in logs
            ],
        }
    )
