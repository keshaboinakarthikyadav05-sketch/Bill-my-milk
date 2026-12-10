import calendar
from datetime import date
from decimal import Decimal
import sqlalchemy as sa
from flask import Blueprint, g, request
from extensions import db
from app.models.billing import MonthlyBill, Payment
from app.models.dairy import Customer
from app.models.delivery import DailyConsumption
from app.permissions.decorators import role_required
from app.services.billing_service import compute_prior_unpaid_balance, serialize_bill
from app.services.customer_service import (
    compute_customer_outstanding_balance,
    serialize_customer,
)
from app.services.payment_service import serialize_payment
from app.services.price_service import get_effective_price
from app.utils.money import compute_daily_charge, quantize_money
from app.utils.responses import error_response, success_response
from app.utils.timezone import business_today

customer_portal_bp = Blueprint(
    "customer_portal", __name__, url_prefix="/api/v1/customer-portal"
)


def _authenticated_customer() -> Customer | None:
    return g.current_user.customer_profile


@customer_portal_bp.get("/dashboard")
@role_required("customer")
def customer_dashboard():
    customer = _authenticated_customer()
    if customer is None:
        return error_response("Customer profile not found.", 404, "CUSTOMER_NOT_FOUND")

    today = business_today()
    _, last_day = calendar.monthrange(today.year, today.month)
    month_start = date(today.year, today.month, 1)
    month_end = date(today.year, today.month, last_day)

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
            DailyConsumption.customer_id == customer.id,
            DailyConsumption.delivery_date >= month_start,
            DailyConsumption.delivery_date <= month_end,
        )
    ).first()
    month_ml = int(month_agg[0] or 0) if month_agg else 0
    month_charges = quantize_money(month_agg[1] if month_agg else 0)

    previous_outstanding = compute_prior_unpaid_balance(
        customer, today.year, today.month
    )
    total_payments = db.session.scalar(
        sa.select(sa.func.coalesce(sa.func.sum(Payment.amount), 0)).where(
            Payment.customer_id == customer.id,
            Payment.is_voided.is_(False),
        )
    )
    current_balance = compute_customer_outstanding_balance(customer)
    latest_bill = db.session.scalar(
        sa.select(MonthlyBill)
        .where(MonthlyBill.customer_id == customer.id, MonthlyBill.is_current.is_(True))
        .order_by(MonthlyBill.billing_year.desc(), MonthlyBill.billing_month.desc())
        .limit(1)
    )

    return success_response(
        data={
            "profile": serialize_customer(customer, include_balance=True),
            "current_month": {
                "year": today.year,
                "month": today.month,
                "total_ml": month_ml,
                "total_litres": f"{month_ml / 1000:.3f}",
                "charges": f"{quantize_money(month_charges):.2f}",
            },
            "previous_outstanding_balance": f"{previous_outstanding:.2f}",
            "payments_made": f"{quantize_money(total_payments):.2f}",
            "current_balance": f"{current_balance:.2f}",
            "latest_invoice": serialize_bill(latest_bill) if latest_bill else None,
            "payment_status": (
                latest_bill.payment_status
                if latest_bill
                else ("paid" if current_balance <= Decimal("0.00") else "pending")
            ),
        }
    )


@customer_portal_bp.get("/consumption")
@role_required("customer")
def customer_consumption():
    customer = _authenticated_customer()
    if customer is None:
        return error_response("Customer profile not found.", 404, "CUSTOMER_NOT_FOUND")

    today = business_today()
    year = request.args.get("year", today.year, type=int)
    month = request.args.get("month", today.month, type=int)
    if not (1 <= month <= 12):
        return error_response("Month must be between 1 and 12.", 422, "INVALID_MONTH")

    _, last_day = calendar.monthrange(year, month)
    start_d = date(year, month, 1)
    end_d = date(year, month, last_day)

    records = db.session.scalars(
        sa.select(DailyConsumption)
        .where(
            DailyConsumption.customer_id == customer.id,
            DailyConsumption.delivery_date >= start_d,
            DailyConsumption.delivery_date <= end_d,
        )
        .order_by(DailyConsumption.delivery_date.asc(), DailyConsumption.session.asc())
    ).all()

    by_date: dict[date, dict] = {}
    for rec in records:
        bucket = by_date.setdefault(
            rec.delivery_date,
            {
                "date": rec.delivery_date.isoformat(),
                "morning_id": None,
                "evening_id": None,
                "morning_ml": 0,
                "morning_status": None,
                "evening_ml": 0,
                "evening_status": None,
                "total_ml": 0,
                "applicable_price_per_litre": f"{rec.applicable_price_per_litre:.2f}",
                "daily_charge": "0.00",
                "is_corrected": False,
            },
        )
        if rec.session == "morning":
            bucket["morning_id"] = str(rec.id)
            bucket["morning_ml"] = rec.quantity_ml
            bucket["morning_status"] = rec.status
        else:
            bucket["evening_id"] = str(rec.id)
            bucket["evening_ml"] = rec.quantity_ml
            bucket["evening_status"] = rec.status
        bucket["total_ml"] = bucket["morning_ml"] + bucket["evening_ml"]
        bucket["applicable_price_per_litre"] = f"{rec.applicable_price_per_litre:.2f}"
        bucket["is_corrected"] = bucket["is_corrected"] or rec.is_corrected

    total_ml = 0
    total_morning_ml = 0
    total_evening_ml = 0
    total_charge = Decimal("0.00")
    days_list = []

    for d in sorted(by_date.keys()):
        b = by_date[d]
        price = Decimal(b["applicable_price_per_litre"])
        if price <= Decimal("0.00"):
            fallback = get_effective_price(customer.id, d)
            price = fallback or Decimal("0.00")
        charge = compute_daily_charge(b["total_ml"], price)
        b["daily_charge"] = f"{charge:.2f}"
        b["morning_litres"] = f"{b['morning_ml'] / 1000:.3f}"
        b["evening_litres"] = f"{b['evening_ml'] / 1000:.3f}"
        b["total_litres"] = f"{b['total_ml'] / 1000:.3f}"
        total_morning_ml += b["morning_ml"]
        total_evening_ml += b["evening_ml"]
        total_ml += b["total_ml"]
        total_charge += charge
        days_list.append(b)

    return success_response(
        data={
            "year": year,
            "month": month,
            "summary": {
                "morning_ml": total_morning_ml,
                "morning_litres": f"{total_morning_ml / 1000:.3f}",
                "evening_ml": total_evening_ml,
                "evening_litres": f"{total_evening_ml / 1000:.3f}",
                "total_ml": total_ml,
                "total_litres": f"{total_ml / 1000:.3f}",
                "total_charge": f"{quantize_money(total_charge):.2f}",
                "days_recorded": len(days_list),
            },
            "days": days_list,
        }
    )


@customer_portal_bp.get("/bills")
@role_required("customer")
def customer_bills():
    customer = _authenticated_customer()
    if customer is None:
        return error_response("Customer profile not found.", 404, "CUSTOMER_NOT_FOUND")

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


@customer_portal_bp.get("/payments")
@role_required("customer")
def customer_payments():
    customer = _authenticated_customer()
    if customer is None:
        return error_response("Customer profile not found.", 404, "CUSTOMER_NOT_FOUND")

    payments = db.session.scalars(
        sa.select(Payment)
        .where(Payment.customer_id == customer.id, Payment.is_voided.is_(False))
        .order_by(Payment.payment_date.desc(), Payment.created_at.desc())
    ).all()
    return success_response(data=[serialize_payment(p) for p in payments])
