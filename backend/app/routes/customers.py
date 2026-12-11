import uuid
import sqlalchemy as sa
from flask import Blueprint, g, request
from extensions import db
from app.models.billing import MonthlyBill, Payment
from app.models.dairy import Customer, StaffAssignment
from app.models.delivery import DailyConsumption
from app.permissions.decorators import get_current_staff_profile, role_required, staff_has_customer_access
from app.schemas import validate_payload
from app.schemas.auth import AdminResetPasswordSchema
from app.schemas.customer import (
    CustomerBulkRegularQtySchema,
    CustomerCreateSchema,
    CustomerDeleteSchema,
    CustomerRestoreSchema,
    CustomerUpdateSchema,
)
from app.services.billing_service import serialize_bill
from app.services.customer_service import (
    bulk_update_regular_quantities,
    create_customer,
    get_customer_deletion_summary,
    reset_customer_password,
    restore_customer,
    serialize_customer,
    serialize_customers_bulk,
    soft_delete_customer,
    update_customer,
)
from app.services.delivery_service import serialize_delivery
from app.services.history_service import (
    get_customer_audit_history,
    get_customer_available_months,
    get_customer_balance_history,
    get_customer_invoice_history,
    get_customer_monthly_history,
    get_customer_payment_history,
)
from app.services.payment_service import serialize_payment
from app.utils.responses import error_response, paginate_query, success_response
from app.utils.timezone import business_today

customers_bp = Blueprint("customers", __name__, url_prefix="/api/v1/customers")


def _parse_uuid(raw_id: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw_id)
    except ValueError:
        return None


@customers_bp.get("")
@role_required("admin", "staff")
def list_customers():
    user = g.current_user
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)
    search = (request.args.get("q") or "").strip()
    status = request.args.get("status", "all").lower()
    staff_filter = request.args.get("staff_id")

    query = db.session.query(Customer)

    if user.role == "staff":
        staff_profile = get_current_staff_profile(user)
        if staff_profile is None:
            return error_response("Staff profile not found.", 404, "STAFF_NOT_FOUND")
        query = query.join(
            StaffAssignment, StaffAssignment.customer_id == Customer.id
        ).filter(
            StaffAssignment.staff_id == staff_profile.id,
            StaffAssignment.is_active.is_(True),
            Customer.is_deleted.is_(False),
        )
    elif staff_filter:
        sf_uuid = _parse_uuid(staff_filter)
        if sf_uuid is None:
            return error_response("Invalid staff_id filter.", 422, "INVALID_UUID")
        query = query.join(
            StaffAssignment, StaffAssignment.customer_id == Customer.id
        ).filter(
            StaffAssignment.staff_id == sf_uuid,
            StaffAssignment.is_active.is_(True),
        )

    include_deleted = (
        user.role == "admin"
        and request.args.get("include_deleted", "false").lower() == "true"
    )
    if status == "deleted" and user.role == "admin":
        query = query.filter(Customer.is_deleted.is_(True))
    else:
        if not include_deleted:
            query = query.filter(Customer.is_deleted.is_(False))
        if status == "active":
            query = query.filter(Customer.is_active.is_(True))
        elif status == "inactive":
            query = query.filter(Customer.is_active.is_(False))

    if search:
        like_term = f"%{search}%"
        query = query.filter(
            sa.or_(
                Customer.full_name.ilike(like_term),
                Customer.whatsapp_number.ilike(like_term),
                Customer.customer_code.ilike(like_term),
                Customer.address.ilike(like_term),
                Customer.area.ilike(like_term),
            )
        )

    sort_by = request.args.get("sort_by", "full_name")
    sort_dir = request.args.get("sort_dir", "asc").lower()
    sort_col = {
        "full_name": Customer.full_name,
        "created_at": Customer.created_at,
        "customer_code": Customer.customer_code,
    }.get(sort_by, Customer.full_name)
    query = query.order_by(sort_col.desc() if sort_dir == "desc" else sort_col.asc())

    items, meta = paginate_query(query, page=page, per_page=per_page)
    include_bal = user.role == "admin"
    return success_response(
        data=serialize_customers_bulk(items, include_balance=include_bal),
        meta=meta,
    )


@customers_bp.post("")
@role_required("admin")
def create_customer_route():
    data = validate_payload(CustomerCreateSchema, request.get_json(silent=True))
    try:
        customer, temp_password = create_customer(data, g.current_user.id)
    except ValueError as exc:
        return error_response(str(exc), 422, "VALIDATION_ERROR")

    return success_response(
        data={
            "customer": serialize_customer(customer),
            "temporary_password": temp_password,
            "must_change_password": True,
        },
        message="Customer created successfully. Share the temporary password once with the customer.",
        status_code=201,
    )


@customers_bp.get("/<customer_id>")
@role_required("admin", "staff")
def get_customer_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")

    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    user = g.current_user
    if user.role == "staff":
        if customer.is_deleted:
            return error_response("Customer not found.", 404, "NOT_FOUND")
        staff_profile = get_current_staff_profile(user)
        if staff_profile is None or not staff_has_customer_access(staff_profile, customer.id):
            return error_response(
                "You do not have access to this unassigned customer.", 403, "FORBIDDEN"
            )

    return success_response(
        data=serialize_customer(customer, include_balance=(user.role == "admin"))
    )


@customers_bp.patch("/bulk-regular-quantity")
@role_required("admin")
def bulk_update_regular_quantity_route():
    data = validate_payload(
        CustomerBulkRegularQtySchema, request.get_json(silent=True)
    )
    try:
        updated = bulk_update_regular_quantities(data["updates"], g.current_user.id)
    except ValueError as exc:
        db.session.rollback()
        return error_response(str(exc), 422, "VALIDATION_ERROR")
    return success_response(
        data={
            "updated_count": len(updated),
            "customers": serialize_customers_bulk(updated, include_balance=False),
        },
        message=f"Updated regular daily milk quantity for {len(updated)} customer(s).",
    )


@customers_bp.patch("/<customer_id>")
@role_required("admin")
def update_customer_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    data = validate_payload(CustomerUpdateSchema, request.get_json(silent=True))
    try:
        updated = update_customer(customer, data, g.current_user.id)
    except ValueError as exc:
        return error_response(str(exc), 422, "VALIDATION_ERROR")
    return success_response(
        data=serialize_customer(updated), message="Customer updated successfully."
    )


@customers_bp.post("/<customer_id>/deactivate")
@role_required("admin")
def deactivate_customer_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    updated = update_customer(customer, {"is_active": False}, g.current_user.id)
    return success_response(
        data=serialize_customer(updated), message="Customer deactivated."
    )


@customers_bp.post("/<customer_id>/reactivate")
@role_required("admin")
def reactivate_customer_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    updated = update_customer(customer, {"is_active": True}, g.current_user.id)
    return success_response(
        data=serialize_customer(updated), message="Customer reactivated."
    )


@customers_bp.get("/<customer_id>/deletion-summary")
@role_required("admin")
def customer_deletion_summary_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")
    return success_response(data=get_customer_deletion_summary(customer))


@customers_bp.delete("/<customer_id>")
@role_required("admin")
def delete_customer_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    payload = validate_payload(CustomerDeleteSchema, request.get_json(silent=True) or {})
    try:
        summary = soft_delete_customer(
            customer, g.current_user.id, reason=payload.get("reason")
        )
    except ValueError as exc:
        return error_response(str(exc), 400, "ALREADY_DELETED")

    return success_response(
        data={"customer": serialize_customer(customer), "summary": summary},
        message="Customer archived safely. All deliveries, invoices, and payment history have been preserved.",
    )


@customers_bp.post("/<customer_id>/restore")
@role_required("admin")
def restore_customer_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    payload = validate_payload(CustomerRestoreSchema, request.get_json(silent=True) or {})
    try:
        restored = restore_customer(
            customer,
            g.current_user.id,
            reactivate=payload.get("reactivate", True),
        )
    except ValueError as exc:
        return error_response(str(exc), 400, "NOT_DELETED")

    return success_response(
        data=serialize_customer(restored),
        message="Customer restored from archive successfully.",
    )


@customers_bp.post("/<customer_id>/reset-password")
@role_required("admin")
def reset_customer_password_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    data = validate_payload(AdminResetPasswordSchema, request.get_json(silent=True) or {})
    temp_pw = reset_customer_password(
        customer,
        g.current_user.id,
        new_password=data.get("new_password"),
        require_change_on_login=data.get("require_change_on_login", True),
    )
    return success_response(
        data={"temporary_password": temp_pw, "must_change_password": data.get("require_change_on_login", True)},
        message="Customer password reset successfully.",
    )


@customers_bp.get("/<customer_id>/deliveries")
@role_required("admin", "staff")
def customer_deliveries_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    user = g.current_user
    if user.role == "staff":
        staff_profile = get_current_staff_profile(user)
        if staff_profile is None or not staff_has_customer_access(staff_profile, customer.id):
            return error_response("Access denied to unassigned customer.", 403, "FORBIDDEN")

    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 31, type=int)
    query = (
        db.session.query(DailyConsumption)
        .filter(DailyConsumption.customer_id == customer.id)
        .order_by(DailyConsumption.delivery_date.desc(), DailyConsumption.session.asc())
    )
    items, meta = paginate_query(query, page=page, per_page=per_page)
    return success_response(data=[serialize_delivery(r) for r in items], meta=meta)


@customers_bp.get("/<customer_id>/bills")
@role_required("admin")
def customer_bills_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    bills = db.session.scalars(
        sa.select(MonthlyBill)
        .where(MonthlyBill.customer_id == customer.id)
        .order_by(
            MonthlyBill.billing_year.desc(),
            MonthlyBill.billing_month.desc(),
            MonthlyBill.version.desc(),
        )
    ).all()
    return success_response(data=[serialize_bill(b) for b in bills])


@customers_bp.get("/<customer_id>/payments")
@role_required("admin")
def customer_payments_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    payments = db.session.scalars(
        sa.select(Payment)
        .where(Payment.customer_id == customer.id)
        .order_by(Payment.payment_date.desc(), Payment.created_at.desc())
    ).all()
    return success_response(data=[serialize_payment(p) for p in payments])


def _load_authorized_customer(customer_id: str) -> tuple[Customer | None, tuple | None]:
    cid = _parse_uuid(customer_id)
    if cid is None:
        return None, error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return None, error_response("Customer not found.", 404, "NOT_FOUND")

    user = g.current_user
    if user.role == "staff":
        if customer.is_deleted:
            return None, error_response("Customer not found.", 404, "NOT_FOUND")
        staff_profile = get_current_staff_profile(user)
        if staff_profile is None or not staff_has_customer_access(
            staff_profile, customer.id
        ):
            return None, error_response(
                "You do not have access to this unassigned customer.", 403, "FORBIDDEN"
            )
    return customer, None


@customers_bp.get("/<customer_id>/available-months")
@role_required("admin", "staff")
def customer_available_months_route(customer_id: str):
    customer, err = _load_authorized_customer(customer_id)
    if err is not None:
        return err
    return success_response(data=get_customer_available_months(customer))


@customers_bp.get("/<customer_id>/monthly-history")
@role_required("admin", "staff")
def customer_monthly_history_route(customer_id: str):
    customer, err = _load_authorized_customer(customer_id)
    if err is not None:
        return err

    today = business_today()
    year = request.args.get("year", today.year, type=int)
    month = request.args.get("month", today.month, type=int)

    try:
        payload = get_customer_monthly_history(
            customer,
            year,
            month,
            include_financial_details=(g.current_user.role == "admin"),
        )
    except ValueError as exc:
        return error_response(str(exc), 422, "INVALID_PERIOD")

    return success_response(data=payload)


@customers_bp.get("/<customer_id>/balance-history")
@role_required("admin", "staff")
def customer_balance_history_route(customer_id: str):
    customer, err = _load_authorized_customer(customer_id)
    if err is not None:
        return err
    return success_response(data=get_customer_balance_history(customer))


@customers_bp.get("/<customer_id>/payment-history")
@role_required("admin")
def customer_payment_history_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")
    return success_response(data=get_customer_payment_history(customer))


@customers_bp.get("/<customer_id>/invoice-history")
@role_required("admin")
def customer_invoice_history_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")
    return success_response(data=get_customer_invoice_history(customer))


@customers_bp.get("/<customer_id>/audit-history")
@role_required("admin")
def customer_audit_history_route(customer_id: str):
    cid = _parse_uuid(customer_id)
    if cid is None:
        return error_response("Invalid customer ID.", 422, "INVALID_UUID")
    customer = db.session.get(Customer, cid)
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")
    limit = min(request.args.get("limit", 100, type=int), 250)
    return success_response(data=get_customer_audit_history(customer, limit=limit))
