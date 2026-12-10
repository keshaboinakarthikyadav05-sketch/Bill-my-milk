import uuid
from flask import Blueprint, g, request
from extensions import db
from app.models.billing import Payment
from app.permissions.decorators import (
    get_current_staff_profile,
    role_required,
    staff_has_customer_access,
)
from app.schemas import validate_payload
from app.schemas.billing import PaymentCreateSchema, PaymentVoidSchema
from app.services.payment_service import (
    record_payment,
    serialize_payment,
    serialize_payments_bulk,
    void_payment,
)
from app.utils.responses import error_response, paginate_query, success_response

payments_bp = Blueprint("payments", __name__, url_prefix="/api/v1/payments")


@payments_bp.get("")
@role_required("admin", "staff", "customer")
def list_payments():
    user = g.current_user
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 25, type=int)
    customer_id = request.args.get("customer_id")
    method = request.args.get("payment_method")
    include_voided = request.args.get("include_voided", "false").lower() == "true"

    query = db.session.query(Payment)

    if user.role == "customer":
        if not user.customer_profile:
            return error_response("Customer profile not found.", 404, "CUSTOMER_NOT_FOUND")
        query = query.filter(Payment.customer_id == user.customer_profile.id)
    elif user.role == "staff":
        staff_profile = get_current_staff_profile(user)
        if staff_profile is None or not staff_profile.can_record_payments:
            return error_response(
                "Staff member is not authorized to view or record payments.",
                403,
                "FORBIDDEN",
            )
        query = query.filter(Payment.received_by_user_id == user.id)
    elif customer_id:
        try:
            query = query.filter(Payment.customer_id == uuid.UUID(customer_id))
        except ValueError:
            return error_response("Invalid customer_id.", 422, "INVALID_UUID")

    if not include_voided:
        query = query.filter(Payment.is_voided.is_(False))
    if method in ("cash", "upi", "bank_transfer", "other"):
        query = query.filter(Payment.payment_method == method)

    query = query.order_by(Payment.payment_date.desc(), Payment.created_at.desc())
    items, meta = paginate_query(query, page=page, per_page=per_page)
    return success_response(data=serialize_payments_bulk(items), meta=meta)


@payments_bp.post("")
@role_required("admin", "staff")
def create_payment():
    user = g.current_user
    data = validate_payload(PaymentCreateSchema, request.get_json(silent=True))

    if user.role == "staff":
        staff_profile = get_current_staff_profile(user)
        if staff_profile is None or not staff_profile.can_record_payments:
            return error_response(
                "You are not authorized by the administrator to record payments.",
                403,
                "FORBIDDEN",
            )
        if not staff_has_customer_access(staff_profile, data["customer_id"]):
            return error_response(
                "You can only record payments for your assigned customers.",
                403,
                "FORBIDDEN",
            )

    try:
        payment = record_payment(data, g.current_user.id)
    except ValueError as exc:
        db.session.rollback()
        return error_response(str(exc), 422, "PAYMENT_ERROR")

    return success_response(
        data=serialize_payment(payment),
        message="Payment recorded and allocated successfully.",
        status_code=201,
    )


@payments_bp.post("/<payment_id>/void")
@role_required("admin")
def void_payment_route(payment_id: str):
    try:
        pid = uuid.UUID(payment_id)
    except ValueError:
        return error_response("Invalid payment ID.", 422, "INVALID_UUID")

    payment = db.session.get(Payment, pid)
    if payment is None:
        return error_response("Payment not found.", 404, "NOT_FOUND")

    data = validate_payload(PaymentVoidSchema, request.get_json(silent=True))
    try:
        voided = void_payment(payment, data["reason"], g.current_user.id)
    except ValueError as exc:
        return error_response(str(exc), 422, "VOID_ERROR")

    return success_response(
        data=serialize_payment(voided),
        message="Payment voided and customer invoice balances recalculated.",
    )
