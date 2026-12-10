import calendar
from datetime import date
from decimal import Decimal
import uuid
import sqlalchemy as sa
from extensions import db
from app.models.billing import BillAdjustment, MonthlyBill, Payment, PaymentAllocation
from app.models.dairy import Customer, MilkPriceHistory
from app.models.delivery import CustomerCorrectionRequest, DailyConsumption
from app.models.integration import AuditLog
from app.services.billing_service import (
    _allocated_sum_for_opening,
    _allocated_sums_for_bills_bulk,
    serialize_bill,
)
from app.services.customer_service import (
    compute_customer_outstanding_balance,
    serialize_customer,
)
from app.services.delivery_service import serialize_deliveries_bulk
from app.services.payment_service import serialize_payments_bulk
from app.services.price_service import get_effective_price
from app.utils.money import compute_daily_charge, quantize_litres, quantize_money, to_decimal
from app.utils.timezone import business_today


def _month_label(year: int, month: int) -> str:
    return f"{calendar.month_name[month]} {year}"


def _previous_year_month(year: int, month: int) -> tuple[int, int]:
    if month == 1:
        return year - 1, 12
    return year, month - 1


def _validate_year_month(year: int, month: int) -> None:
    if year < 2000 or year > 2100:
        raise ValueError("Year must be between 2000 and 2100.")
    if month < 1 or month > 12:
        raise ValueError("Month must be between 1 and 12.")


def get_customer_available_months(customer: Customer) -> list[dict]:
    """
    Return distinct relevant billing/consumption months for a customer sorted newest-first,
    combining recorded deliveries, generated bills, payments, and active service span up to today.
    """
    today = business_today()
    month_keys: set[tuple[int, int]] = {(today.year, today.month)}

    # Summarize deliveries & bills for each month key in SQL
    agg_rows = db.session.execute(
        sa.select(
            sa.extract("year", DailyConsumption.delivery_date),
            sa.extract("month", DailyConsumption.delivery_date),
            sa.func.coalesce(sa.func.sum(DailyConsumption.quantity_ml), 0),
            sa.func.count(DailyConsumption.id),
        )
        .where(DailyConsumption.customer_id == customer.id)
        .group_by(
            sa.extract("year", DailyConsumption.delivery_date),
            sa.extract("month", DailyConsumption.delivery_date),
        )
    ).all()
    ml_by_ym: dict[tuple[int, int], int] = {}
    cnt_by_ym: dict[tuple[int, int], int] = {}
    for y_raw, m_raw, sum_ml, cnt in agg_rows:
        ym = (int(y_raw), int(m_raw))
        month_keys.add(ym)
        ml_by_ym[ym] = int(sum_ml or 0)
        cnt_by_ym[ym] = int(cnt or 0)

    current_bills = {
        (b.billing_year, b.billing_month): b
        for b in db.session.scalars(
            sa.select(MonthlyBill).where(
                MonthlyBill.customer_id == customer.id,
                MonthlyBill.is_current.is_(True),
            )
        ).all()
    }
    for ym_bill in current_bills:
        month_keys.add(ym_bill)

    payment_periods = db.session.execute(
        sa.select(
            sa.extract("year", Payment.payment_date),
            sa.extract("month", Payment.payment_date),
        )
        .where(
            Payment.customer_id == customer.id,
            Payment.is_voided.is_(False),
        )
        .distinct()
    ).all()
    for py, pm in payment_periods:
        month_keys.add((int(py), int(pm)))

    # Include calendar months from service start (capped to max 36 months) up to today/service_end
    span_end = min(today, customer.service_end_date or today)
    span_start = customer.service_start_date
    if span_start <= span_end:
        y, m = span_end.year, span_end.month
        steps = 0
        while (y > span_start.year or (y == span_start.year and m >= span_start.month)) and steps < 36:
            month_keys.add((y, m))
            y, m = _previous_year_month(y, m)
            steps += 1

    result = []
    for y, m in sorted(month_keys, reverse=True):
        bill = current_bills.get((y, m))
        total_ml = ml_by_ym.get((y, m), 0)
        result.append(
            {
                "year": y,
                "month": m,
                "label": _month_label(y, m),
                "total_ml": total_ml,
                "total_litres": f"{quantize_litres(total_ml):.3f}",
                "deliveries_count": cnt_by_ym.get((y, m), 0),
                "has_bill": bill is not None,
                "bill_status": bill.status if bill else None,
                "bill_payment_status": bill.payment_status if bill else None,
            }
        )
    return result


def get_customer_monthly_balance_breakdown(
    customer: Customer, year: int, month: int
) -> dict:
    """
    Compute exact Decimal previous-month dues, earlier prior dues, selected-month bill/charges,
    payments credited, unallocated advance, and net payable without double-counting.
    """
    _validate_year_month(year, month)
    _, last_day = calendar.monthrange(year, month)
    month_start = date(year, month, 1)
    month_end = date(year, month, last_day)
    prev_year, prev_month = _previous_year_month(year, month)

    opening_total = quantize_money(customer.opening_balance)
    opening_paid = _allocated_sum_for_opening(customer.id)
    unpaid_opening = max(Decimal("0.00"), opening_total - opening_paid)

    prior_bills = db.session.scalars(
        sa.select(MonthlyBill)
        .where(
            MonthlyBill.customer_id == customer.id,
            MonthlyBill.is_current.is_(True),
            sa.or_(
                MonthlyBill.billing_year < year,
                sa.and_(
                    MonthlyBill.billing_year == year,
                    MonthlyBill.billing_month < month,
                ),
            ),
        )
        .order_by(MonthlyBill.billing_year.asc(), MonthlyBill.billing_month.asc())
    ).all()

    prev_month_bill: MonthlyBill | None = None
    earlier_bills_unpaid = Decimal("0.00")
    previous_month_due = Decimal("0.00")
    previous_month_billed = Decimal("0.00")
    previous_month_paid = Decimal("0.00")

    allocated_prior_map = _allocated_sums_for_bills_bulk([pb.id for pb in prior_bills])

    for pb in prior_bills:
        own_charges = quantize_money(pb.milk_charges) + quantize_money(
            pb.adjustments_amount
        )
        paid = allocated_prior_map.get(pb.id, Decimal("0.00"))
        own_unpaid = max(Decimal("0.00"), own_charges - paid)
        if pb.billing_year == prev_year and pb.billing_month == prev_month:
            prev_month_bill = pb
            previous_month_billed = quantize_money(own_charges)
            previous_month_paid = quantize_money(paid)
            previous_month_due = quantize_money(own_unpaid)
        else:
            earlier_bills_unpaid += own_unpaid

    earlier_prior_dues = quantize_money(unpaid_opening + earlier_bills_unpaid)
    total_prior_dues = quantize_money(earlier_prior_dues + previous_month_due)

    # Check if previous month or earlier months have unbilled deliveries
    billed_prior_ym = {(pb.billing_year, pb.billing_month) for pb in prior_bills}
    prior_consumptions = db.session.execute(
        sa.select(
            DailyConsumption.delivery_date,
            DailyConsumption.quantity_ml,
            DailyConsumption.applicable_price_per_litre,
        ).where(
            DailyConsumption.customer_id == customer.id,
            DailyConsumption.delivery_date < month_start,
        )
    ).all()
    prev_month_unbilled = Decimal("0.00")
    earlier_unbilled = Decimal("0.00")
    for deliv_date, qty_ml, price_pl in prior_consumptions:
        ym = (deliv_date.year, deliv_date.month)
        if ym in billed_prior_ym:
            continue
        charge = compute_daily_charge(qty_ml, price_pl)
        if ym == (prev_year, prev_month):
            prev_month_unbilled += charge
        else:
            earlier_unbilled += charge
    prev_month_unbilled = quantize_money(prev_month_unbilled)
    prior_unbilled_accrued = quantize_money(prev_month_unbilled + earlier_unbilled)

    # Selected month bill & accrued consumption
    selected_bill = db.session.scalar(
        sa.select(MonthlyBill).where(
            MonthlyBill.customer_id == customer.id,
            MonthlyBill.billing_year == year,
            MonthlyBill.billing_month == month,
            MonthlyBill.is_current.is_(True),
        )
    )

    month_consumptions = db.session.execute(
        sa.select(
            DailyConsumption.quantity_ml,
            DailyConsumption.applicable_price_per_litre,
        ).where(
            DailyConsumption.customer_id == customer.id,
            DailyConsumption.delivery_date >= month_start,
            DailyConsumption.delivery_date <= month_end,
        )
    ).all()
    live_month_charges = quantize_money(
        sum(
            (compute_daily_charge(qty_ml, price_pl) for qty_ml, price_pl in month_consumptions),
            Decimal("0.00"),
        )
    )

    if selected_bill is not None:
        selected_milk_charges = quantize_money(selected_bill.milk_charges)
        selected_adjustments = quantize_money(selected_bill.adjustments_amount)
        selected_paid = _allocated_sums_for_bills_bulk([selected_bill.id]).get(
            selected_bill.id, Decimal("0.00")
        )
        selected_own_charges = quantize_money(selected_milk_charges + selected_adjustments)
        selected_own_due = max(Decimal("0.00"), selected_own_charges - selected_paid)
    else:
        selected_milk_charges = live_month_charges
        selected_adjustments = Decimal("0.00")
        selected_paid = Decimal("0.00")
        selected_own_charges = live_month_charges
        selected_own_due = live_month_charges

    # Total valid payments received within selected month
    payments_in_month_total = quantize_money(
        db.session.scalar(
            sa.select(sa.func.coalesce(sa.func.sum(Payment.amount), 0)).where(
                Payment.customer_id == customer.id,
                Payment.is_voided.is_(False),
                Payment.payment_date >= month_start,
                Payment.payment_date <= month_end,
            )
        )
    )

    # Unallocated customer advance credit
    all_valid_paid = quantize_money(
        db.session.scalar(
            sa.select(sa.func.coalesce(sa.func.sum(Payment.amount), 0)).where(
                Payment.customer_id == customer.id,
                Payment.is_voided.is_(False),
            )
        )
    )
    all_allocated = quantize_money(
        db.session.scalar(
            sa.select(
                sa.func.coalesce(sa.func.sum(PaymentAllocation.allocated_amount), 0)
            )
            .join(Payment, Payment.id == PaymentAllocation.payment_id)
            .where(
                Payment.customer_id == customer.id,
                Payment.is_voided.is_(False),
            )
        )
    )
    unallocated_advance = max(Decimal("0.00"), quantize_money(all_valid_paid - all_allocated))

    overall_outstanding = compute_customer_outstanding_balance(customer)

    if selected_bill is not None:
        net_payable = quantize_money(selected_bill.balance_due)
    else:
        net_payable = max(
            Decimal("0.00"),
            quantize_money(total_prior_dues + selected_own_due - unallocated_advance),
        )

    return {
        "year": year,
        "month": month,
        "period_label": _month_label(year, month),
        "opening_balance_total": f"{opening_total:.2f}",
        "unpaid_opening_balance": f"{unpaid_opening:.2f}",
        "previous_month": {
            "year": prev_year,
            "month": prev_month,
            "label": _month_label(prev_year, prev_month),
            "status": (
                "billed"
                if prev_month_bill is not None
                else ("unbilled" if prev_month_unbilled > Decimal("0.00") else "no_activity")
            ),
            "invoice_number": prev_month_bill.invoice_number if prev_month_bill else None,
            "payment_status": prev_month_bill.payment_status if prev_month_bill else None,
            "billed_amount": f"{previous_month_billed:.2f}",
            "paid_amount": f"{previous_month_paid:.2f}",
            "due_amount": f"{previous_month_due:.2f}",
            "unbilled_charges": f"{prev_month_unbilled:.2f}",
        },
        "earlier_prior_dues": f"{earlier_prior_dues:.2f}",
        "total_prior_dues": f"{total_prior_dues:.2f}",
        "prior_unbilled_accrued": f"{prior_unbilled_accrued:.2f}",
        "selected_month": {
            "has_bill": selected_bill is not None,
            "bill_id": str(selected_bill.id) if selected_bill else None,
            "invoice_number": selected_bill.invoice_number if selected_bill else None,
            "bill_status": selected_bill.status if selected_bill else "unbilled",
            "payment_status": (
                selected_bill.payment_status if selected_bill else "unbilled"
            ),
            "milk_charges": f"{selected_milk_charges:.2f}",
            "live_accrued_charges": f"{live_month_charges:.2f}",
            "adjustments_amount": f"{selected_adjustments:.2f}",
            "own_charges": f"{selected_own_charges:.2f}",
            "paid_allocated": f"{selected_paid:.2f}",
            "own_due": f"{selected_own_due:.2f}",
        },
        "payments_in_month": f"{payments_in_month_total:.2f}",
        "unallocated_advance": f"{unallocated_advance:.2f}",
        "net_payable": f"{net_payable:.2f}",
        "overall_outstanding_balance": f"{overall_outstanding:.2f}",
    }


def get_customer_monthly_history(
    customer: Customer,
    year: int,
    month: int,
    *,
    include_financial_details: bool = True,
) -> dict:
    """
    Build authoritative full-month day-by-day delivery sheet + summary + dues breakdown
    for either Staff or Admin customer history pages.
    """
    _validate_year_month(year, month)
    _, last_day = calendar.monthrange(year, month)
    month_start = date(year, month, 1)
    month_end = date(year, month, last_day)
    today = business_today()

    records = db.session.scalars(
        sa.select(DailyConsumption)
        .where(
            DailyConsumption.customer_id == customer.id,
            DailyConsumption.delivery_date >= month_start,
            DailyConsumption.delivery_date <= month_end,
        )
        .order_by(DailyConsumption.delivery_date.asc(), DailyConsumption.session.asc())
    ).all()

    by_day_session: dict[tuple[date, str], DailyConsumption] = {
        (rec.delivery_date, rec.session): rec for rec in records
    }
    serialized_by_id = {
        item["id"]: item for item in serialize_deliveries_bulk(records)
    }
    price_history_rows = db.session.scalars(
        sa.select(MilkPriceHistory)
        .where(
            MilkPriceHistory.customer_id == customer.id,
            MilkPriceHistory.effective_from <= month_end,
        )
        .order_by(MilkPriceHistory.effective_from.desc())
    ).all()

    def _price_on(target_d: date) -> Decimal | None:
        for pr in price_history_rows:
            if pr.effective_from <= target_d and (
                pr.effective_to is None or pr.effective_to >= target_d
            ):
                return quantize_money(pr.price_per_litre)
        return None

    morning_total_ml = 0
    evening_total_ml = 0
    total_charges = Decimal("0.00")
    delivered_days_count = 0
    delivered_sessions_count = 0
    not_taken_count = 0
    missing_sessions_count = 0
    scheduled_sessions_to_date = 0

    days = []
    for day_num in range(1, last_day + 1):
        d = date(year, month, day_num)
        in_service = (
            d >= customer.service_start_date
            and (customer.service_end_date is None or d <= customer.service_end_date)
        )
        is_future = d > today
        m_rec = by_day_session.get((d, "morning"))
        e_rec = by_day_session.get((d, "evening"))

        m_expected = in_service and customer.morning_enabled
        e_expected = in_service and customer.evening_enabled

        if m_rec is not None:
            m_state = m_rec.status
            if m_rec.status == "delivered":
                delivered_sessions_count += 1
            else:
                not_taken_count += 1
            if m_expected and not is_future:
                scheduled_sessions_to_date += 1
        elif m_expected and not is_future:
            m_state = "missing"
            missing_sessions_count += 1
            scheduled_sessions_to_date += 1
        elif m_expected and is_future:
            m_state = "upcoming"
        else:
            m_state = "not_scheduled"

        if e_rec is not None:
            e_state = e_rec.status
            if e_rec.status == "delivered":
                delivered_sessions_count += 1
            else:
                not_taken_count += 1
            if e_expected and not is_future:
                scheduled_sessions_to_date += 1
        elif e_expected and not is_future:
            e_state = "missing"
            missing_sessions_count += 1
            scheduled_sessions_to_date += 1
        elif e_expected and is_future:
            e_state = "upcoming"
        else:
            e_state = "not_scheduled"

        m_ml = m_rec.quantity_ml if (m_rec and m_rec.status == "delivered") else 0
        e_ml = e_rec.quantity_ml if (e_rec and e_rec.status == "delivered") else 0
        day_ml = m_ml + e_ml
        morning_total_ml += m_ml
        evening_total_ml += e_ml
        if day_ml > 0:
            delivered_days_count += 1

        m_charge = (
            compute_daily_charge(m_rec.quantity_ml, m_rec.applicable_price_per_litre)
            if m_rec
            else Decimal("0.00")
        )
        e_charge = (
            compute_daily_charge(e_rec.quantity_ml, e_rec.applicable_price_per_litre)
            if e_rec
            else Decimal("0.00")
        )
        day_charge = quantize_money(m_charge + e_charge)
        total_charges += day_charge

        eff_price = (
            m_rec.applicable_price_per_litre
            if m_rec
            else (
                e_rec.applicable_price_per_litre
                if e_rec
                else _price_on(d)
            )
        )

        days.append(
            {
                "date": d.isoformat(),
                "day": day_num,
                "weekday": d.strftime("%a"),
                "in_service": in_service,
                "is_future": is_future,
                "morning_state": m_state,
                "evening_state": e_state,
                "morning": serialized_by_id.get(str(m_rec.id)) if m_rec else None,
                "evening": serialized_by_id.get(str(e_rec.id)) if e_rec else None,
                "day_total_ml": day_ml,
                "day_total_litres": f"{quantize_litres(day_ml):.3f}",
                "effective_price_per_litre": (
                    f"{quantize_money(eff_price):.2f}" if eff_price is not None else None
                ),
                "day_charge": f"{day_charge:.2f}",
                "has_correction": bool(
                    (m_rec and m_rec.is_corrected) or (e_rec and e_rec.is_corrected)
                ),
            }
        )

    total_ml = morning_total_ml + evening_total_ml
    total_charges = quantize_money(total_charges)

    balance_summary = get_customer_monthly_balance_breakdown(customer, year, month)
    available_months = get_customer_available_months(customer)

    payload = {
        "customer": serialize_customer(
            customer, include_balance=include_financial_details
        ),
        "period": {
            "year": year,
            "month": month,
            "label": _month_label(year, month),
            "month_start": month_start.isoformat(),
            "month_end": month_end.isoformat(),
            "days_in_month": last_day,
        },
        "summary": {
            "morning_ml": morning_total_ml,
            "morning_litres": f"{quantize_litres(morning_total_ml):.3f}",
            "evening_ml": evening_total_ml,
            "evening_litres": f"{quantize_litres(evening_total_ml):.3f}",
            "total_ml": total_ml,
            "total_litres": f"{quantize_litres(total_ml):.3f}",
            "delivered_days": delivered_days_count,
            "delivered_sessions_count": delivered_sessions_count,
            "not_taken_count": not_taken_count,
            "missing_sessions_count": missing_sessions_count,
            "scheduled_sessions_to_date": scheduled_sessions_to_date,
            "milk_charges": f"{total_charges:.2f}",
        },
        "balance_summary": balance_summary,
        "available_months": available_months,
        "days": days,
    }

    if include_financial_details:
        selected_bill = db.session.scalar(
            sa.select(MonthlyBill).where(
                MonthlyBill.customer_id == customer.id,
                MonthlyBill.billing_year == year,
                MonthlyBill.billing_month == month,
                MonthlyBill.is_current.is_(True),
            )
        )
        payload["selected_bill"] = (
            serialize_bill(selected_bill) if selected_bill else None
        )

    return payload


def get_customer_balance_history(customer: Customer) -> dict:
    """Return chronological month-by-month billing & dues ledger summary for a customer."""
    bills = db.session.scalars(
        sa.select(MonthlyBill)
        .where(
            MonthlyBill.customer_id == customer.id,
            MonthlyBill.is_current.is_(True),
        )
        .order_by(MonthlyBill.billing_year.desc(), MonthlyBill.billing_month.desc())
    ).all()

    opening_total = quantize_money(customer.opening_balance)
    opening_paid = _allocated_sum_for_opening(customer.id)
    opening_unpaid = max(Decimal("0.00"), opening_total - opening_paid)

    months = []
    for bill in bills:
        own_charges = quantize_money(bill.milk_charges) + quantize_money(
            bill.adjustments_amount
        )
        paid = quantize_money(bill.amount_paid)
        own_due = max(Decimal("0.00"), own_charges - paid)
        months.append(
            {
                "year": bill.billing_year,
                "month": bill.billing_month,
                "label": _month_label(bill.billing_year, bill.billing_month),
                "bill_id": str(bill.id),
                "invoice_number": bill.invoice_number,
                "version": bill.version,
                "status": bill.status,
                "payment_status": bill.payment_status,
                "total_litres": f"{bill.total_litres:.3f}",
                "milk_charges": f"{bill.milk_charges:.2f}",
                "adjustments_amount": f"{bill.adjustments_amount:.2f}",
                "previous_balance": f"{bill.previous_balance:.2f}",
                "total_payable": f"{bill.total_payable:.2f}",
                "amount_paid": f"{paid:.2f}",
                "own_due": f"{own_due:.2f}",
                "balance_due": f"{bill.balance_due:.2f}",
                "due_date": bill.due_date.isoformat(),
            }
        )

    overall_outstanding = compute_customer_outstanding_balance(customer)
    return {
        "customer_id": str(customer.id),
        "opening_balance": f"{opening_total:.2f}",
        "opening_paid": f"{opening_paid:.2f}",
        "opening_unpaid": f"{opening_unpaid:.2f}",
        "overall_outstanding_balance": f"{overall_outstanding:.2f}",
        "months": months,
    }


def get_customer_payment_history(customer: Customer) -> list[dict]:
    payments = db.session.scalars(
        sa.select(Payment)
        .where(Payment.customer_id == customer.id)
        .order_by(Payment.payment_date.desc(), Payment.created_at.desc())
    ).all()
    return [serialize_payment(p) for p in payments]


def get_customer_invoice_history(customer: Customer) -> list[dict]:
    bills = db.session.scalars(
        sa.select(MonthlyBill)
        .where(MonthlyBill.customer_id == customer.id)
        .order_by(
            MonthlyBill.billing_year.desc(),
            MonthlyBill.billing_month.desc(),
            MonthlyBill.version.desc(),
        )
    ).all()
    results = []
    for bill in bills:
        serialized = serialize_bill(bill)
        adjustments = db.session.scalars(
            sa.select(BillAdjustment)
            .where(BillAdjustment.bill_id == bill.id)
            .order_by(BillAdjustment.created_at.asc())
        ).all()
        serialized["adjustments"] = [
            {
                "id": str(adj.id),
                "amount": f"{adj.amount:.2f}",
                "reason": adj.reason,
                "created_at": adj.created_at.isoformat() if adj.created_at else None,
            }
            for adj in adjustments
        ]
        results.append(serialized)
    return results


def get_customer_audit_history(customer: Customer, limit: int = 100) -> list[dict]:
    """
    Collect all relevant audit log events tied directly to this customer or its
    deliveries, bills, payments, and correction requests.
    """
    consumption_ids = [
        str(cid)
        for cid in db.session.scalars(
            sa.select(DailyConsumption.id).where(
                DailyConsumption.customer_id == customer.id
            )
        ).all()
    ]
    bill_ids = [
        str(bid)
        for bid in db.session.scalars(
            sa.select(MonthlyBill.id).where(MonthlyBill.customer_id == customer.id)
        ).all()
    ]
    payment_ids = [
        str(pid)
        for pid in db.session.scalars(
            sa.select(Payment.id).where(Payment.customer_id == customer.id)
        ).all()
    ]
    corr_ids = [
        str(crid)
        for crid in db.session.scalars(
            sa.select(CustomerCorrectionRequest.id).where(
                CustomerCorrectionRequest.customer_id == customer.id
            )
        ).all()
    ]

    clauses = [
        sa.and_(
            AuditLog.entity_type == "customer",
            AuditLog.entity_id == str(customer.id),
        )
    ]
    if consumption_ids:
        clauses.append(
            sa.and_(
                AuditLog.entity_type == "daily_consumption",
                AuditLog.entity_id.in_(consumption_ids),
            )
        )
    if bill_ids:
        clauses.append(
            sa.and_(
                AuditLog.entity_type == "monthly_bill",
                AuditLog.entity_id.in_(bill_ids),
            )
        )
    if payment_ids:
        clauses.append(
            sa.and_(
                AuditLog.entity_type == "payment",
                AuditLog.entity_id.in_(payment_ids),
            )
        )
    if corr_ids:
        clauses.append(
            sa.and_(
                AuditLog.entity_type == "correction_request",
                AuditLog.entity_id.in_(corr_ids),
            )
        )

    logs = db.session.scalars(
        sa.select(AuditLog)
        .where(sa.or_(*clauses))
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    ).all()

    return [
        {
            "id": str(l.id),
            "actor_user_id": str(l.actor_user_id) if l.actor_user_id else None,
            "actor_role": l.actor_role,
            "action": l.action,
            "entity_type": l.entity_type,
            "entity_id": l.entity_id,
            "reason": l.reason,
            "before_state": l.before_state,
            "after_state": l.after_state,
            "created_at": l.created_at.isoformat() if l.created_at else None,
        }
        for l in logs
    ]
