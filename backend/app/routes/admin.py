from datetime import date, timedelta
from decimal import Decimal
import calendar
import uuid
import sqlalchemy as sa
from flask import Blueprint, g, request
from extensions import db
from app.models.billing import MonthlyBill, Payment
from app.models.dairy import Customer, MilkType, StaffProfile
from app.models.delivery import CustomerCorrectionRequest, DailyConsumption
from app.models.integration import AuditLog
from app.models.user import User, UserSession
from app.permissions.decorators import auth_required, role_required
from app.schemas import validate_payload
from app.schemas.auth import AdminCreateAccountSchema
from app.schemas.customer import MilkTypeCreateSchema
from app.services.audit_service import record_audit_log
from app.services.billing_service import serialize_bills_bulk
from app.services.bootstrap_service import ensure_default_milk_types
from app.services.payment_service import serialize_payments_bulk
from app.services.staff_service import get_bulk_staff_daily_stats
from app.utils.money import quantize_money, to_decimal
from app.utils.passwords import hash_password, validate_password_strength
from app.utils.responses import error_response, paginate_query, success_response
from app.utils.timezone import business_today, utc_now

admin_bp = Blueprint("admin", __name__, url_prefix="/api/v1/admin")
milk_types_bp = Blueprint("milk_types", __name__, url_prefix="/api/v1/milk-types")


@milk_types_bp.get("")
@role_required("admin", "staff", "customer")
def list_milk_types():
    ensure_default_milk_types()
    db.session.commit()
    only_active = request.args.get("active_only", "false").lower() == "true"
    stmt = sa.select(MilkType).order_by(MilkType.name.asc())
    if only_active:
        stmt = stmt.where(MilkType.is_active.is_(True))
    items = db.session.scalars(stmt).all()
    return success_response(data=[m.to_dict() for m in items])


@milk_types_bp.post("")
@role_required("admin")
def create_milk_type():
    data = validate_payload(MilkTypeCreateSchema, request.get_json(silent=True))
    code = data["code"].strip().lower().replace(" ", "_")
    dup = db.session.scalar(sa.select(MilkType).where(MilkType.code == code))
    if dup is not None:
        return error_response(f"Milk type code '{code}' already exists.", 409, "DUPLICATE_CODE")

    mt = MilkType(
        code=code,
        name=data["name"].strip(),
        default_price_per_litre=quantize_money(data["default_price_per_litre"]),
        is_active=True,
    )
    db.session.add(mt)
    db.session.flush()
    record_audit_log(
        action="milk_type.created",
        entity_type="milk_type",
        entity_id=str(mt.id),
        actor_user_id=g.current_user.id,
        after_state=mt.to_dict(),
    )
    db.session.commit()
    return success_response(data=mt.to_dict(), message="Milk type created.", status_code=201)


@admin_bp.get("/dashboard")
@role_required("admin")
def dashboard():
    today = business_today()
    month_start = date(today.year, today.month, 1)
    _, last_day = calendar.monthrange(today.year, today.month)
    month_end = date(today.year, today.month, last_day)

    cust_counts = db.session.execute(
        sa.select(
            sa.func.coalesce(
                sa.func.sum(sa.case((Customer.is_deleted.is_(False), 1), else_=0)), 0
            ),
            sa.func.coalesce(
                sa.func.sum(
                    sa.case(
                        (sa.and_(Customer.is_deleted.is_(False), Customer.is_active.is_(True)), 1),
                        else_=0,
                    )
                ),
                0,
            ),
            sa.func.coalesce(
                sa.func.sum(sa.case((Customer.is_deleted.is_(True), 1), else_=0)), 0
            ),
        )
    ).first()
    total_customers = int(cust_counts[0] or 0) if cust_counts else 0
    active_customers = int(cust_counts[1] or 0) if cust_counts else 0
    inactive_customers = total_customers - active_customers
    deleted_customers = int(cust_counts[2] or 0) if cust_counts else 0

    scalar_counts = db.session.execute(
        sa.select(
            sa.select(sa.func.count(StaffProfile.id))
            .where(StaffProfile.is_active.is_(True))
            .scalar_subquery(),
            sa.select(sa.func.count(CustomerCorrectionRequest.id))
            .where(CustomerCorrectionRequest.status == "pending")
            .scalar_subquery(),
        )
    ).first()
    total_staff = int(scalar_counts[0] or 0) if scalar_counts else 0
    pending_correction_requests = int(scalar_counts[1] or 0) if scalar_counts else 0

    today_session_rows = db.session.execute(
        sa.select(
            DailyConsumption.session,
            sa.func.coalesce(sa.func.sum(DailyConsumption.quantity_ml), 0),
        )
        .where(DailyConsumption.delivery_date == today)
        .group_by(DailyConsumption.session)
    ).all()
    today_by_session = {sess: int(qty or 0) for sess, qty in today_session_rows}
    today_morning_ml = today_by_session.get("morning", 0)
    today_evening_ml = today_by_session.get("evening", 0)
    today_total_ml = today_morning_ml + today_evening_ml

    month_agg = db.session.execute(
        sa.select(
            sa.func.coalesce(sa.func.sum(DailyConsumption.quantity_ml), 0),
            sa.func.coalesce(
                sa.func.sum(
                    sa.func.round(
                        sa.cast(DailyConsumption.quantity_ml, sa.Numeric(14, 4))
                        * DailyConsumption.applicable_price_per_litre
                        / sa.literal(1000),
                        2,
                    )
                ),
                0,
            ),
        ).where(
            DailyConsumption.delivery_date >= month_start,
            DailyConsumption.delivery_date <= month_end,
        )
    ).first()
    month_total_ml = int(month_agg[0] or 0) if month_agg else 0
    month_accrued_amount = quantize_money(month_agg[1] if month_agg else 0)

    fin_row = db.session.execute(
        sa.select(
            sa.select(sa.func.coalesce(sa.func.sum(MonthlyBill.milk_charges), 0))
            .where(
                MonthlyBill.billing_year == today.year,
                MonthlyBill.billing_month == today.month,
                MonthlyBill.is_current.is_(True),
            )
            .scalar_subquery(),
            sa.select(sa.func.coalesce(sa.func.sum(Customer.opening_balance), 0)).scalar_subquery(),
            sa.select(
                sa.func.coalesce(
                    sa.func.sum(MonthlyBill.milk_charges + MonthlyBill.adjustments_amount), 0
                )
            )
            .where(MonthlyBill.is_current.is_(True))
            .scalar_subquery(),
            sa.select(sa.func.coalesce(sa.func.sum(Payment.amount), 0))
            .where(Payment.is_voided.is_(False))
            .scalar_subquery(),
        )
    ).first()
    month_billed_amount = fin_row[0] if fin_row else 0
    total_opening = fin_row[1] if fin_row else 0
    total_billed_all = fin_row[2] if fin_row else 0
    total_collected = fin_row[3] if fin_row else 0
    total_outstanding = quantize_money(
        to_decimal(total_opening) + to_decimal(total_billed_all) - to_decimal(total_collected)
    )

    # Pending delivery entries for today using lightweight column tuples (no full ORM hydration)
    scheduled_rows = db.session.execute(
        sa.select(Customer.id, Customer.morning_enabled, Customer.evening_enabled).where(
            Customer.is_deleted.is_(False),
            Customer.is_active.is_(True),
            Customer.service_start_date <= today,
            sa.or_(
                Customer.service_end_date.is_(None), Customer.service_end_date >= today
            ),
        )
    ).all()
    recorded_keys = set(
        db.session.execute(
            sa.select(DailyConsumption.customer_id, DailyConsumption.session).where(
                DailyConsumption.delivery_date == today
            )
        ).all()
    )
    pending_morning = sum(
        1
        for cid, m_en, _ in scheduled_rows
        if m_en and (cid, "morning") not in recorded_keys
    )
    pending_evening = sum(
        1
        for cid, _, e_en in scheduled_rows
        if e_en and (cid, "evening") not in recorded_keys
    )
    pending_total = pending_morning + pending_evening

    recent_invoices = db.session.scalars(
        sa.select(MonthlyBill)
        .where(MonthlyBill.is_current.is_(True))
        .order_by(MonthlyBill.created_at.desc())
        .limit(6)
    ).all()

    recent_payments = db.session.scalars(
        sa.select(Payment)
        .where(Payment.is_voided.is_(False))
        .order_by(Payment.payment_date.desc(), Payment.created_at.desc())
        .limit(6)
    ).all()

    staff_list = db.session.scalars(
        sa.select(StaffProfile)
        .where(StaffProfile.is_active.is_(True))
        .order_by(StaffProfile.full_name.asc())
    ).all()
    staff_stats = get_bulk_staff_daily_stats(staff_list, today)

    # Last 14 days delivery trend via SQL GROUP BY
    chart_start = today - timedelta(days=13)
    trend_rows = db.session.execute(
        sa.select(
            DailyConsumption.delivery_date,
            DailyConsumption.session,
            sa.func.coalesce(sa.func.sum(DailyConsumption.quantity_ml), 0),
        )
        .where(
            DailyConsumption.delivery_date >= chart_start,
            DailyConsumption.delivery_date <= today,
        )
        .group_by(DailyConsumption.delivery_date, DailyConsumption.session)
    ).all()
    daily_trend_map = {}
    for i in range(14):
        d = chart_start + timedelta(days=i)
        daily_trend_map[d.isoformat()] = {
            "date": d.isoformat(),
            "morning_litres": 0.0,
            "evening_litres": 0.0,
            "total_litres": 0.0,
        }
    for d_date, sess, sum_ml in trend_rows:
        key = d_date.isoformat()
        if key in daily_trend_map:
            litres = round(int(sum_ml or 0) / 1000.0, 3)
            if sess == "morning":
                daily_trend_map[key]["morning_litres"] = round(
                    daily_trend_map[key]["morning_litres"] + litres, 3
                )
            else:
                daily_trend_map[key]["evening_litres"] = round(
                    daily_trend_map[key]["evening_litres"] + litres, 3
                )
            daily_trend_map[key]["total_litres"] = round(
                daily_trend_map[key]["morning_litres"]
                + daily_trend_map[key]["evening_litres"],
                3,
            )

    return success_response(
        data={
            "business_date": today.isoformat(),
            "customers": {
                "total": total_customers,
                "active": active_customers,
                "inactive": inactive_customers,
                "deleted": deleted_customers,
            },
            "total_staff": total_staff,
            "today_supply": {
                "morning_ml": today_morning_ml,
                "morning_litres": f"{today_morning_ml / 1000:.3f}",
                "evening_ml": today_evening_ml,
                "evening_litres": f"{today_evening_ml / 1000:.3f}",
                "total_ml": today_total_ml,
                "total_litres": f"{today_total_ml / 1000:.3f}",
            },
            "current_month": {
                "year": today.year,
                "month": today.month,
                "total_ml": month_total_ml,
                "total_litres": f"{month_total_ml / 1000:.3f}",
                "accrued_amount": f"{quantize_money(month_accrued_amount):.2f}",
                "billed_amount": f"{quantize_money(month_billed_amount):.2f}",
            },
            "financials": {
                "total_collected": f"{quantize_money(total_collected):.2f}",
                "total_outstanding": f"{total_outstanding:.2f}",
            },
            "pending_deliveries": {
                "morning": pending_morning,
                "evening": pending_evening,
                "total": pending_total,
            },
            "pending_correction_requests": pending_correction_requests,
            "recent_invoices": serialize_bills_bulk(recent_invoices),
            "recent_payments": serialize_payments_bulk(recent_payments),
            "staff_completion_stats": staff_stats,
            "delivery_trend": list(daily_trend_map.values()),
        }
    )


@admin_bp.get("/audit-logs")
@role_required("admin")
def list_audit_logs():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 25, type=int)
    entity_type = request.args.get("entity_type")
    action = request.args.get("action")
    entity_id = request.args.get("entity_id")

    query = db.session.query(AuditLog)
    if entity_type:
        query = query.filter(AuditLog.entity_type == entity_type)
    if action:
        query = query.filter(AuditLog.action.ilike(f"%{action}%"))
    if entity_id:
        query = query.filter(AuditLog.entity_id == entity_id)
    query = query.order_by(AuditLog.created_at.desc())

    items, meta = paginate_query(query, page=page, per_page=per_page)

    return success_response(
        data=[
            {
                "id": str(log.id),
                "actor_user_id": str(log.actor_user_id) if log.actor_user_id else None,
                "actor_role": log.actor_role,
                "action": log.action,
                "entity_type": log.entity_type,
                "entity_id": log.entity_id,
                "reason": log.reason,
                "before_state": log.before_state,
                "after_state": log.after_state,
                "ip_address": log.ip_address,
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in items
        ],
        meta=meta,
    )


@admin_bp.get("/admins")
@role_required("admin")
def list_admins():
    admins = db.session.scalars(
        sa.select(User)
        .where(User.role == "admin")
        .order_by(User.created_at.asc())
    ).all()
    return success_response(data=[a.to_safe_dict() for a in admins])


@admin_bp.post("/admins")
@role_required("admin")
def create_admin_account():
    return error_response(
        "Only an authenticated Manager can create Administrator accounts in the Manager Portal.",
        403,
        "MANAGER_ONLY",
    )


@admin_bp.post("/admins/<admin_id>/toggle-active")
@role_required("admin")
def toggle_admin_active(admin_id: str):
    return error_response(
        "Only an authenticated Manager can activate or deactivate Administrator accounts in the Manager Portal.",
        403,
        "MANAGER_ONLY",
    )
