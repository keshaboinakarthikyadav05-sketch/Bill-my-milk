import calendar
from datetime import date
import uuid
import sqlalchemy as sa
from flask import Blueprint, g, request
from extensions import db
from app.models.billing import MonthlyBill
from app.models.dairy import Customer
from app.permissions.decorators import role_required
from app.schemas import validate_payload
from app.schemas.billing import (
    BillAdjustmentSchema,
    BillReviseSchema,
    BulkGenerateBillSchema,
    GenerateBillSchema,
)
from app.services.billing_service import (
    add_bill_adjustment,
    compute_bill_preview,
    finalize_bill,
    generate_monthly_bill,
    recalculate_draft_bill,
    revise_finalized_bill,
    serialize_bill,
    serialize_bills_bulk,
)
from app.utils.money import to_decimal
from app.utils.responses import error_response, paginate_query, success_response

billing_bp = Blueprint("billing", __name__, url_prefix="/api/v1/billing")


@billing_bp.get("")
@role_required("admin", "customer")
def list_bills():
    user = g.current_user
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)
    year = request.args.get("year", type=int)
    month = request.args.get("month", type=int)
    status = request.args.get("status")
    payment_status = request.args.get("payment_status")
    customer_id = request.args.get("customer_id")
    current_only = request.args.get("current_only", "true").lower() == "true"

    query = db.session.query(MonthlyBill)
    if user.role == "customer":
        if not user.customer_profile:
            return error_response("Customer profile not found.", 404, "CUSTOMER_NOT_FOUND")
        query = query.filter(MonthlyBill.customer_id == user.customer_profile.id)
    elif customer_id:
        try:
            query = query.filter(MonthlyBill.customer_id == uuid.UUID(customer_id))
        except ValueError:
            return error_response("Invalid customer_id.", 422, "INVALID_UUID")

    if current_only:
        query = query.filter(MonthlyBill.is_current.is_(True))
    if year:
        query = query.filter(MonthlyBill.billing_year == year)
    if month:
        query = query.filter(MonthlyBill.billing_month == month)
    if status in ("draft", "finalized", "revised", "adjusted"):
        query = query.filter(MonthlyBill.status == status)
    if payment_status in ("pending", "partially_paid", "paid", "overdue"):
        query = query.filter(MonthlyBill.payment_status == payment_status)

    query = query.order_by(
        MonthlyBill.billing_year.desc(),
        MonthlyBill.billing_month.desc(),
        MonthlyBill.created_at.desc(),
    )
    items, meta = paginate_query(query, page=page, per_page=per_page)
    return success_response(data=serialize_bills_bulk(items), meta=meta)


@billing_bp.get("/<bill_id>")
@role_required("admin", "customer")
def get_bill(bill_id: str):
    try:
        bid = uuid.UUID(bill_id)
    except ValueError:
        return error_response("Invalid bill ID.", 422, "INVALID_UUID")

    bill = db.session.get(MonthlyBill, bid)
    if bill is None:
        return error_response("Invoice not found.", 404, "NOT_FOUND")

    if g.current_user.role == "customer":
        if not g.current_user.customer_profile or bill.customer_id != g.current_user.customer_profile.id:
            return error_response("You cannot access another customer's invoice.", 403, "FORBIDDEN")

    return success_response(data=serialize_bill(bill, include_items=True))


@billing_bp.post("/preview")
@role_required("admin")
def preview_bill():
    data = validate_payload(GenerateBillSchema, request.get_json(silent=True))
    customer = db.session.get(Customer, data["customer_id"])
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    try:
        preview = compute_bill_preview(customer, data["year"], data["month"])
    except ValueError as exc:
        return error_response(str(exc), 422, "BILLING_PREVIEW_ERROR")
    return success_response(data=preview)


@billing_bp.post("/generate")
@role_required("admin")
def generate_bill_route():
    data = validate_payload(GenerateBillSchema, request.get_json(silent=True))
    customer = db.session.get(Customer, data["customer_id"])
    if customer is None:
        return error_response("Customer not found.", 404, "NOT_FOUND")

    try:
        bill = generate_monthly_bill(
            customer,
            data["year"],
            data["month"],
            g.current_user.id,
            finalize=data.get("finalize", False),
            notes=data.get("notes"),
        )
    except FileExistsError as exc:
        return error_response(str(exc), 409, "DUPLICATE_INVOICE")
    except ValueError as exc:
        return error_response(str(exc), 422, "BILLING_ERROR")

    return success_response(
        data=serialize_bill(bill, include_items=True),
        message="Monthly bill generated successfully.",
        status_code=201,
    )


@billing_bp.post("/generate-bulk")
@role_required("admin")
def generate_bulk_bills_route():
    data = validate_payload(BulkGenerateBillSchema, request.get_json(silent=True))
    year = data["year"]
    month = data["month"]
    finalize = data.get("finalize", False)
    _, last_day = calendar.monthrange(year, month)
    month_start = date(year, month, 1)
    month_end = date(year, month, last_day)

    stmt = sa.select(Customer).where(
        Customer.service_start_date <= month_end,
        sa.or_(Customer.service_end_date.is_(None), Customer.service_end_date >= month_start),
    )
    if data.get("customer_ids"):
        stmt = stmt.where(Customer.id.in_(data["customer_ids"]), Customer.is_deleted.is_(False))
    else:
        stmt = stmt.where(Customer.is_active.is_(True), Customer.is_deleted.is_(False))

    customers = db.session.scalars(stmt.order_by(Customer.full_name.asc())).all()
    created = []
    skipped = []

    for customer in customers:
        try:
            bill = generate_monthly_bill(
                customer, year, month, g.current_user.id, finalize=finalize
            )
            created.append(serialize_bill(bill))
        except FileExistsError as exc:
            skipped.append(
                {
                    "customer_id": str(customer.id),
                    "customer_name": customer.full_name,
                    "reason": str(exc),
                }
            )
        except ValueError as exc:
            db.session.rollback()
            skipped.append(
                {
                    "customer_id": str(customer.id),
                    "customer_name": customer.full_name,
                    "reason": str(exc),
                }
            )

    return success_response(
        data={
            "year": year,
            "month": month,
            "generated_count": len(created),
            "skipped_count": len(skipped),
            "generated": created,
            "skipped": skipped,
        },
        message=f"Generated {len(created)} invoice(s); skipped {len(skipped)}.",
        status_code=201 if created else 200,
    )


@billing_bp.post("/<bill_id>/recalculate")
@role_required("admin")
def recalculate_bill_route(bill_id: str):
    try:
        bid = uuid.UUID(bill_id)
    except ValueError:
        return error_response("Invalid bill ID.", 422, "INVALID_UUID")
    bill = db.session.get(MonthlyBill, bid)
    if bill is None:
        return error_response("Invoice not found.", 404, "NOT_FOUND")

    try:
        updated = recalculate_draft_bill(bill, g.current_user.id)
    except ValueError as exc:
        return error_response(str(exc), 409, "IMMUTABLE_INVOICE")
    return success_response(
        data=serialize_bill(updated, include_items=True),
        message="Draft invoice recalculated.",
    )


@billing_bp.post("/<bill_id>/finalize")
@role_required("admin")
def finalize_bill_route(bill_id: str):
    try:
        bid = uuid.UUID(bill_id)
    except ValueError:
        return error_response("Invalid bill ID.", 422, "INVALID_UUID")
    bill = db.session.get(MonthlyBill, bid)
    if bill is None:
        return error_response("Invoice not found.", 404, "NOT_FOUND")

    try:
        finalized = finalize_bill(bill, g.current_user.id)
    except ValueError as exc:
        return error_response(str(exc), 409, "ALREADY_FINALIZED")
    return success_response(
        data=serialize_bill(finalized, include_items=True),
        message="Invoice finalized and PDF generated.",
    )


@billing_bp.post("/<bill_id>/adjust")
@role_required("admin")
def adjust_bill_route(bill_id: str):
    try:
        bid = uuid.UUID(bill_id)
    except ValueError:
        return error_response("Invalid bill ID.", 422, "INVALID_UUID")
    bill = db.session.get(MonthlyBill, bid)
    if bill is None:
        return error_response("Invoice not found.", 404, "NOT_FOUND")

    data = validate_payload(BillAdjustmentSchema, request.get_json(silent=True))
    try:
        adjusted = add_bill_adjustment(
            bill, to_decimal(data["amount"]), data["reason"], g.current_user.id
        )
    except ValueError as exc:
        return error_response(str(exc), 422, "ADJUSTMENT_ERROR")

    return success_response(
        data=serialize_bill(adjusted, include_items=True),
        message="Adjustment recorded against invoice.",
    )


@billing_bp.post("/<bill_id>/revise")
@role_required("admin")
def revise_bill_route(bill_id: str):
    try:
        bid = uuid.UUID(bill_id)
    except ValueError:
        return error_response("Invalid bill ID.", 422, "INVALID_UUID")
    bill = db.session.get(MonthlyBill, bid)
    if bill is None:
        return error_response("Invoice not found.", 404, "NOT_FOUND")

    data = validate_payload(BillReviseSchema, request.get_json(silent=True))
    try:
        revised = revise_finalized_bill(
            bill,
            reason=data["reason"],
            actor_user_id=g.current_user.id,
            finalize=data.get("finalize", True),
            notes=data.get("notes"),
        )
    except ValueError as exc:
        return error_response(str(exc), 422, "REVISION_ERROR")

    return success_response(
        data=serialize_bill(revised, include_items=True),
        message=f"Created revised invoice {revised.invoice_number}; original snapshot preserved.",
        status_code=201,
    )
