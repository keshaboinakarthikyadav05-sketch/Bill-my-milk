import calendar
from datetime import date, timedelta
from decimal import Decimal
import uuid
import sqlalchemy as sa
from extensions import db
from app.models.billing import (
    BillAdjustment,
    BillItem,
    InvoiceFileRecord,
    MonthlyBill,
    Payment,
    PaymentAllocation,
)
from app.models.dairy import Customer
from app.models.delivery import DailyConsumption
from app.services.audit_service import record_audit_log
from app.services.bootstrap_service import ensure_default_settings
from app.services.price_service import get_effective_price
from app.utils.money import (
    compute_daily_charge,
    quantize_litres,
    quantize_money,
    to_decimal,
)
from app.utils.timezone import business_today, utc_now


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    _, last_day = calendar.monthrange(year, month)
    return date(year, month, 1), date(year, month, last_day)


def _allocated_sums_for_bills_bulk(bill_ids: list[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
    if not bill_ids:
        return {}
    rows = db.session.execute(
        sa.select(
            PaymentAllocation.bill_id,
            sa.func.coalesce(sa.func.sum(PaymentAllocation.allocated_amount), 0),
        )
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(
            PaymentAllocation.bill_id.in_(bill_ids),
            Payment.is_voided.is_(False),
        )
        .group_by(PaymentAllocation.bill_id)
    ).all()
    return {bid: quantize_money(val) for bid, val in rows if bid is not None}


def _allocated_sum_for_bill(bill_id: uuid.UUID) -> Decimal:
    return _allocated_sums_for_bills_bulk([bill_id]).get(bill_id, Decimal("0.00"))


def _allocated_sum_for_opening(customer_id: uuid.UUID) -> Decimal:
    val = db.session.scalar(
        sa.select(sa.func.coalesce(sa.func.sum(PaymentAllocation.allocated_amount), 0))
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(
            Payment.customer_id == customer_id,
            Payment.is_voided.is_(False),
            PaymentAllocation.bill_id.is_(None),
        )
    )
    return quantize_money(val)


def compute_prior_unpaid_balance(
    customer: Customer, year: int, month: int
) -> Decimal:
    """
    Compute remaining unpaid balance strictly before (year, month):
    unpaid_opening + sum(prior current bill own_charges - allocated_to_prior_bill).
    """
    opening_paid = _allocated_sum_for_opening(customer.id)
    unpaid_opening = max(
        Decimal("0.00"), quantize_money(customer.opening_balance) - opening_paid
    )

    prior_bills = db.session.scalars(
        sa.select(MonthlyBill).where(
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
    ).all()

    allocated_map = _allocated_sums_for_bills_bulk([pb.id for pb in prior_bills])
    total_prior_unpaid = unpaid_opening
    for pb in prior_bills:
        own_charges = quantize_money(pb.milk_charges) + quantize_money(
            pb.adjustments_amount
        )
        paid = allocated_map.get(pb.id, Decimal("0.00"))
        total_prior_unpaid += max(Decimal("0.00"), own_charges - paid)

    return quantize_money(total_prior_unpaid)


def refresh_customer_bill_balances(customer_id: uuid.UUID) -> None:
    """
    Recompute amount_paid, balance_due, and payment_status across all current bills
    for a customer using payment allocations without mutating immutable milk_charges.
    """
    customer = db.session.get(Customer, customer_id)
    if customer is None:
        return

    today = business_today()
    bills = db.session.scalars(
        sa.select(MonthlyBill)
        .where(
            MonthlyBill.customer_id == customer_id,
            MonthlyBill.is_current.is_(True),
        )
        .order_by(MonthlyBill.billing_year.asc(), MonthlyBill.billing_month.asc())
    ).all()

    opening_paid = _allocated_sum_for_opening(customer_id)
    running_prior_unpaid = max(
        Decimal("0.00"), quantize_money(customer.opening_balance) - opening_paid
    )
    allocated_map = _allocated_sums_for_bills_bulk([bill.id for bill in bills])

    for bill in bills:
        own_charges = quantize_money(bill.milk_charges) + quantize_money(
            bill.adjustments_amount
        )
        own_paid = allocated_map.get(bill.id, Decimal("0.00"))
        own_unpaid = max(Decimal("0.00"), own_charges - own_paid)

        bill.amount_paid = own_paid
        bill.balance_due = quantize_money(running_prior_unpaid + own_unpaid)

        if own_unpaid == Decimal("0.00"):
            bill.payment_status = "paid"
        elif today > bill.due_date:
            bill.payment_status = "overdue"
        elif own_paid > Decimal("0.00"):
            bill.payment_status = "partially_paid"
        else:
            bill.payment_status = "pending"

        running_prior_unpaid = quantize_money(running_prior_unpaid + own_unpaid)


def _apply_unallocated_advances_to_bill(bill: MonthlyBill) -> Decimal:
    """
    Apply any unallocated credit from active customer payments to opening balance,
    then prior unpaid bills, then this bill (up to its own charges).
    Returns the amount allocated to this bill.
    """
    customer = db.session.get(Customer, bill.customer_id)
    if customer is None:
        return Decimal("0.00")

    active_payments = db.session.scalars(
        sa.select(Payment)
        .where(Payment.customer_id == customer.id, Payment.is_voided.is_(False))
        .order_by(Payment.payment_date.asc(), Payment.created_at.asc())
    ).all()

    # Calculate unallocated remainder per payment
    pay_remainders: list[tuple[Payment, Decimal]] = []
    for payment in active_payments:
        already = db.session.scalar(
            sa.select(
                sa.func.coalesce(sa.func.sum(PaymentAllocation.allocated_amount), 0)
            ).where(PaymentAllocation.payment_id == payment.id)
        )
        rem = quantize_money(payment.amount) - quantize_money(already)
        if rem > Decimal("0.00"):
            pay_remainders.append((payment, rem))

    if not pay_remainders:
        return _allocated_sum_for_bill(bill.id)

    # First settle any unpaid opening balance
    opening_unpaid = max(
        Decimal("0.00"),
        quantize_money(customer.opening_balance)
        - _allocated_sum_for_opening(customer.id),
    )
    updated_remainders: list[tuple[Payment, Decimal]] = []
    for payment, rem in pay_remainders:
        if opening_unpaid > Decimal("0.00") and rem > Decimal("0.00"):
            take = min(opening_unpaid, rem)
            db.session.add(
                PaymentAllocation(
                    payment_id=payment.id,
                    bill_id=None,
                    allocated_amount=take,
                )
            )
            opening_unpaid -= take
            rem -= take
        if rem > Decimal("0.00"):
            updated_remainders.append((payment, rem))

    # Next settle any unpaid prior bills strictly before this bill's period
    prior_bills = db.session.scalars(
        sa.select(MonthlyBill)
        .where(
            MonthlyBill.customer_id == customer.id,
            MonthlyBill.is_current.is_(True),
            sa.or_(
                MonthlyBill.billing_year < bill.billing_year,
                sa.and_(
                    MonthlyBill.billing_year == bill.billing_year,
                    MonthlyBill.billing_month < bill.billing_month,
                ),
            ),
        )
        .order_by(MonthlyBill.billing_year.asc(), MonthlyBill.billing_month.asc())
    ).all()

    for pb in prior_bills:
        pb_own = quantize_money(pb.milk_charges) + quantize_money(pb.adjustments_amount)
        pb_unpaid = max(Decimal("0.00"), pb_own - _allocated_sum_for_bill(pb.id))
        for idx, (payment, rem) in enumerate(updated_remainders):
            if pb_unpaid <= Decimal("0.00"):
                break
            if rem <= Decimal("0.00"):
                continue
            take = min(pb_unpaid, rem)
            db.session.add(
                PaymentAllocation(
                    payment_id=payment.id,
                    bill_id=pb.id,
                    allocated_amount=take,
                )
            )
            pb_unpaid -= take
            updated_remainders[idx] = (payment, rem - take)

    # Finally apply remaining advance to THIS bill
    own_charges = quantize_money(bill.milk_charges) + quantize_money(
        bill.adjustments_amount
    )
    own_unpaid = max(Decimal("0.00"), own_charges - _allocated_sum_for_bill(bill.id))
    for idx, (payment, rem) in enumerate(updated_remainders):
        if own_unpaid <= Decimal("0.00"):
            break
        if rem <= Decimal("0.00"):
            continue
        take = min(own_unpaid, rem)
        db.session.add(
            PaymentAllocation(
                payment_id=payment.id,
                bill_id=bill.id,
                allocated_amount=take,
            )
        )
        own_unpaid -= take
        updated_remainders[idx] = (payment, rem - take)

    db.session.flush()
    return _allocated_sum_for_bill(bill.id)


def compute_bill_preview(customer: Customer, year: int, month: int) -> dict:
    """Compute exact daily line items and totals for a customer and billing period without persisting."""
    month_start, month_end = _month_bounds(year, month)
    eff_start = max(month_start, customer.service_start_date)
    eff_end = min(month_end, customer.service_end_date or month_end)
    if eff_start > eff_end:
        raise ValueError(
            f"Customer '{customer.full_name}' service dates ({customer.service_start_date} to "
            f"{customer.service_end_date or 'ongoing'}) do not overlap {year}-{month:02d}."
        )

    consumptions = db.session.scalars(
        sa.select(DailyConsumption)
        .where(
            DailyConsumption.customer_id == customer.id,
            DailyConsumption.delivery_date >= eff_start,
            DailyConsumption.delivery_date <= eff_end,
        )
        .order_by(DailyConsumption.delivery_date.asc(), DailyConsumption.session.asc())
    ).all()

    by_date: dict[date, dict] = {}
    for rec in consumptions:
        if rec.session == "morning" and not customer.morning_enabled:
            continue
        if rec.session == "evening" and not customer.evening_enabled:
            continue

        day_bucket = by_date.setdefault(
            rec.delivery_date,
            {
                "delivery_date": rec.delivery_date,
                "morning_ml": 0,
                "evening_ml": 0,
                "morning_status": None,
                "evening_status": None,
                "price": quantize_money(rec.applicable_price_per_litre),
            },
        )
        if rec.session == "morning":
            day_bucket["morning_ml"] = 0 if rec.status == "not_taken" else rec.quantity_ml
            day_bucket["morning_status"] = rec.status
        else:
            day_bucket["evening_ml"] = 0 if rec.status == "not_taken" else rec.quantity_ml
            day_bucket["evening_status"] = rec.status
        day_bucket["price"] = quantize_money(rec.applicable_price_per_litre)

    items = []
    total_ml = 0
    milk_charges = Decimal("0.00")

    for d in sorted(by_date.keys()):
        bucket = by_date[d]
        day_ml = bucket["morning_ml"] + bucket["evening_ml"]
        price = bucket["price"]
        if price <= Decimal("0.00"):
            fallback_price = get_effective_price(customer.id, d)
            price = fallback_price if fallback_price else Decimal("0.00")
        day_charge = compute_daily_charge(day_ml, price)
        total_ml += day_ml
        milk_charges += day_charge
        items.append(
            {
                "delivery_date": d.isoformat(),
                "morning_ml": bucket["morning_ml"],
                "evening_ml": bucket["evening_ml"],
                "total_ml": day_ml,
                "morning_status": bucket["morning_status"],
                "evening_status": bucket["evening_status"],
                "applicable_price_per_litre": f"{price:.2f}",
                "daily_charge": f"{day_charge:.2f}",
            }
        )

    milk_charges = quantize_money(milk_charges)
    total_litres = quantize_litres(total_ml)
    previous_balance = compute_prior_unpaid_balance(customer, year, month)

    return {
        "customer_id": str(customer.id),
        "customer_name": customer.full_name,
        "year": year,
        "month": month,
        "effective_start": eff_start.isoformat(),
        "effective_end": eff_end.isoformat(),
        "total_milk_ml": total_ml,
        "total_litres": f"{total_litres:.3f}",
        "milk_charges": f"{milk_charges:.2f}",
        "previous_balance": f"{previous_balance:.2f}",
        "estimated_total_payable": f"{quantize_money(previous_balance + milk_charges):.2f}",
        "items": items,
    }


def _next_invoice_number(prefix: str, year: int, month: int, version: int = 1, base_number: str | None = None) -> str:
    if base_number and version > 1:
        base_root = base_number.split("-R")[0]
        return f"{base_root}-R{version}"

    pattern = f"{prefix}-{year}{month:02d}-%"
    existing = db.session.scalars(
        sa.select(MonthlyBill.invoice_number)
        .where(MonthlyBill.invoice_number.like(pattern))
        .order_by(sa.func.length(MonthlyBill.invoice_number).desc(), MonthlyBill.invoice_number.desc())
        .limit(25)
    ).all()
    max_seq = 0
    for inv in existing:
        parts = inv.split("-")
        if len(parts) >= 3 and parts[2].isdigit():
            max_seq = max(max_seq, int(parts[2]))
    return f"{prefix}-{year}{month:02d}-{max_seq + 1:04d}"


def _build_snapshots(customer: Customer) -> tuple[dict, dict]:
    settings = ensure_default_settings()
    customer_snap = {
        "customer_id": str(customer.id),
        "customer_code": customer.customer_code,
        "full_name": customer.full_name,
        "whatsapp_number": customer.whatsapp_number,
        "alternate_phone": customer.alternate_phone,
        "address": customer.address,
        "area": customer.area,
        "milk_type_name": customer.milk_type.name if customer.milk_type else "Milk",
        "milk_type_code": customer.milk_type.code if customer.milk_type else "milk",
    }
    business_snap = {
        "dairy_name": settings.dairy_name,
        "tagline": settings.tagline,
        "phone": settings.phone,
        "email": settings.email,
        "address": settings.address,
        "gst_number": settings.gst_number,
        "upi_id": settings.upi_id,
        "upi_payee_name": settings.upi_payee_name,
        "bank_details": settings.bank_details,
        "payment_instructions": settings.payment_instructions,
    }
    return customer_snap, business_snap


def _populate_bill_from_preview(bill: MonthlyBill, preview: dict, due_days: int):
    bill.items.clear()
    db.session.flush()

    for item in preview["items"]:
        bill.items.append(
            BillItem(
                delivery_date=date.fromisoformat(item["delivery_date"]),
                morning_ml=item["morning_ml"],
                evening_ml=item["evening_ml"],
                total_ml=item["total_ml"],
                morning_status=item["morning_status"],
                evening_status=item["evening_status"],
                applicable_price_per_litre=to_decimal(item["applicable_price_per_litre"]),
                daily_charge=to_decimal(item["daily_charge"]),
            )
        )

    bill.total_milk_ml = preview["total_milk_ml"]
    bill.total_litres = to_decimal(preview["total_litres"])
    bill.milk_charges = to_decimal(preview["milk_charges"])
    bill.previous_balance = to_decimal(preview["previous_balance"])

    _, month_end = _month_bounds(bill.billing_year, bill.billing_month)
    bill.due_date = month_end + timedelta(days=due_days)


def generate_monthly_bill(
    customer: Customer,
    year: int,
    month: int,
    actor_user_id: uuid.UUID,
    *,
    finalize: bool = False,
    notes: str | None = None,
) -> MonthlyBill:
    existing = db.session.scalar(
        sa.select(MonthlyBill).where(
            MonthlyBill.customer_id == customer.id,
            MonthlyBill.billing_year == year,
            MonthlyBill.billing_month == month,
            MonthlyBill.is_current.is_(True),
        )
    )
    if existing is not None:
        raise FileExistsError(
            f"An invoice ({existing.invoice_number}) already exists for "
            f"{customer.full_name} for {year}-{month:02d}."
        )

    settings = ensure_default_settings()
    preview = compute_bill_preview(customer, year, month)
    customer_snap, business_snap = _build_snapshots(customer)

    bill = MonthlyBill(
        invoice_number=_next_invoice_number(settings.invoice_prefix or "DF", year, month),
        customer_id=customer.id,
        billing_year=year,
        billing_month=month,
        version=1,
        is_current=True,
        status="draft",
        due_date=business_today(),
        customer_snapshot=customer_snap,
        business_snapshot=business_snap,
        notes=notes,
        created_by_user_id=actor_user_id,
    )
    _populate_bill_from_preview(bill, preview, settings.default_due_days)
    db.session.add(bill)
    db.session.flush()

    credited = _apply_unallocated_advances_to_bill(bill)
    # Recompute previous_balance in case unallocated advances just settled prior bills
    bill.previous_balance = compute_prior_unpaid_balance(customer, year, month)
    bill.payments_credited = credited
    bill.total_payable = quantize_money(
        bill.previous_balance + bill.milk_charges + bill.adjustments_amount - credited
    )
    refresh_customer_bill_balances(customer.id)

    record_audit_log(
        action="billing.generated",
        entity_type="monthly_bill",
        entity_id=str(bill.id),
        actor_user_id=actor_user_id,
        after_state={
            "invoice_number": bill.invoice_number,
            "customer_id": str(customer.id),
            "period": f"{year}-{month:02d}",
            "milk_charges": f"{bill.milk_charges:.2f}",
            "previous_balance": f"{bill.previous_balance:.2f}",
            "total_payable": f"{bill.total_payable:.2f}",
        },
    )
    db.session.commit()

    if finalize:
        return finalize_bill(bill, actor_user_id)
    return bill


def recalculate_draft_bill(bill: MonthlyBill, actor_user_id: uuid.UUID) -> MonthlyBill:
    if bill.status != "draft" or bill.finalized_at is not None:
        raise ValueError(
            "Cannot recalculate a finalized invoice. Use revise or adjustment instead."
        )
    customer = db.session.get(Customer, bill.customer_id)
    settings = ensure_default_settings()
    preview = compute_bill_preview(customer, bill.billing_year, bill.billing_month)
    customer_snap, business_snap = _build_snapshots(customer)

    bill.customer_snapshot = customer_snap
    bill.business_snapshot = business_snap
    _populate_bill_from_preview(bill, preview, settings.default_due_days)
    db.session.flush()

    credited = _apply_unallocated_advances_to_bill(bill)
    bill.previous_balance = compute_prior_unpaid_balance(
        customer, bill.billing_year, bill.billing_month
    )
    bill.payments_credited = credited
    bill.total_payable = quantize_money(
        bill.previous_balance + bill.milk_charges + bill.adjustments_amount - credited
    )
    refresh_customer_bill_balances(customer.id)

    record_audit_log(
        action="billing.draft_recalculated",
        entity_type="monthly_bill",
        entity_id=str(bill.id),
        actor_user_id=actor_user_id,
        after_state={
            "milk_charges": f"{bill.milk_charges:.2f}",
            "total_payable": f"{bill.total_payable:.2f}",
        },
    )
    db.session.commit()
    return bill


def finalize_bill(bill: MonthlyBill, actor_user_id: uuid.UUID) -> MonthlyBill:
    if bill.status in ("finalized", "revised", "adjusted") and bill.finalized_at is not None:
        raise ValueError("Invoice is already finalized.")

    customer = db.session.get(Customer, bill.customer_id)
    customer_snap, business_snap = _build_snapshots(customer)
    bill.customer_snapshot = customer_snap
    bill.business_snapshot = business_snap
    bill.finalized_at = utc_now()
    bill.finalized_by_user_id = actor_user_id
    bill.status = "revised" if bill.version > 1 else "finalized"
    bill.frozen_snapshot = {
        "invoice_number": bill.invoice_number,
        "version": bill.version,
        "total_milk_ml": bill.total_milk_ml,
        "total_litres": f"{bill.total_litres:.3f}",
        "milk_charges": f"{bill.milk_charges:.2f}",
        "previous_balance": f"{bill.previous_balance:.2f}",
        "adjustments_amount": f"{bill.adjustments_amount:.2f}",
        "payments_credited": f"{bill.payments_credited:.2f}",
        "total_payable": f"{bill.total_payable:.2f}",
        "finalized_at": bill.finalized_at.isoformat(),
    }

    refresh_customer_bill_balances(customer.id)

    # Generate and store private PDF invoice immediately upon finalization
    from app.services.pdf_service import ensure_invoice_pdf_generated
    ensure_invoice_pdf_generated(bill)

    record_audit_log(
        action="billing.finalized",
        entity_type="monthly_bill",
        entity_id=str(bill.id),
        actor_user_id=actor_user_id,
        after_state=bill.frozen_snapshot,
    )
    db.session.commit()
    return bill


def add_bill_adjustment(
    bill: MonthlyBill, amount: Decimal, reason: str, actor_user_id: uuid.UUID
) -> MonthlyBill:
    if bill.status == "draft":
        raise ValueError("Draft bills should be recalculated directly before finalizing.")
    if not bill.is_current:
        raise ValueError("Cannot adjust a superseded historical invoice.")

    quantized = quantize_money(amount)
    if quantized == Decimal("0.00"):
        raise ValueError("Adjustment amount cannot be zero.")

    before = {
        "status": bill.status,
        "adjustments_amount": f"{bill.adjustments_amount:.2f}",
        "total_payable": f"{bill.total_payable:.2f}",
    }

    adj = BillAdjustment(
        bill_id=bill.id,
        amount=quantized,
        reason=reason.strip(),
        created_by_user_id=actor_user_id,
    )
    db.session.add(adj)

    bill.adjustments_amount = quantize_money(bill.adjustments_amount + quantized)
    bill.status = "adjusted"
    bill.total_payable = quantize_money(
        bill.previous_balance
        + bill.milk_charges
        + bill.adjustments_amount
        - bill.payments_credited
    )
    refresh_customer_bill_balances(bill.customer_id)

    record_audit_log(
        action="billing.adjusted",
        entity_type="monthly_bill",
        entity_id=str(bill.id),
        actor_user_id=actor_user_id,
        reason=reason.strip(),
        before_state=before,
        after_state={
            "status": bill.status,
            "adjustment_added": f"{quantized:.2f}",
            "adjustments_amount": f"{bill.adjustments_amount:.2f}",
            "total_payable": f"{bill.total_payable:.2f}",
        },
    )
    db.session.commit()
    return bill


def revise_finalized_bill(
    original_bill: MonthlyBill,
    reason: str,
    actor_user_id: uuid.UUID,
    *,
    finalize: bool = True,
    notes: str | None = None,
) -> MonthlyBill:
    """
    Create a revised version of a finalized bill while preserving the original
    finalized bill record and its frozen snapshot intact.
    """
    if original_bill.status == "draft":
        raise ValueError("Draft invoices can be recalculated directly without revision.")
    if not original_bill.is_current:
        raise ValueError("Only the current active invoice for this period can be revised.")

    customer = db.session.get(Customer, original_bill.customer_id)
    settings = ensure_default_settings()

    # Preserve original row immutable except marking it superseded for this period
    original_bill.is_current = False
    db.session.flush()

    # Transfer payment allocations from original_bill -> new revised bill so no payments are lost or double-counted
    existing_allocs = db.session.scalars(
        sa.select(PaymentAllocation).where(PaymentAllocation.bill_id == original_bill.id)
    ).all()

    new_version = original_bill.version + 1
    new_inv_num = _next_invoice_number(
        settings.invoice_prefix or "DF",
        original_bill.billing_year,
        original_bill.billing_month,
        version=new_version,
        base_number=original_bill.invoice_number,
    )
    customer_snap, business_snap = _build_snapshots(customer)

    revised = MonthlyBill(
        invoice_number=new_inv_num,
        customer_id=customer.id,
        billing_year=original_bill.billing_year,
        billing_month=original_bill.billing_month,
        version=new_version,
        is_current=True,
        parent_bill_id=original_bill.id,
        status="draft",
        due_date=original_bill.due_date,
        customer_snapshot=customer_snap,
        business_snapshot=business_snap,
        notes=notes or f"Revision of {original_bill.invoice_number}: {reason.strip()}",
        created_by_user_id=actor_user_id,
    )
    preview = compute_bill_preview(
        customer, original_bill.billing_year, original_bill.billing_month
    )
    _populate_bill_from_preview(revised, preview, settings.default_due_days)
    db.session.add(revised)
    db.session.flush()

    for alloc in existing_allocs:
        alloc.bill_id = revised.id
    db.session.flush()

    credited = _apply_unallocated_advances_to_bill(revised)
    revised.previous_balance = compute_prior_unpaid_balance(
        customer, revised.billing_year, revised.billing_month
    )
    revised.payments_credited = credited
    revised.total_payable = quantize_money(
        revised.previous_balance
        + revised.milk_charges
        + revised.adjustments_amount
        - credited
    )
    refresh_customer_bill_balances(customer.id)

    record_audit_log(
        action="billing.revised",
        entity_type="monthly_bill",
        entity_id=str(revised.id),
        actor_user_id=actor_user_id,
        reason=reason.strip(),
        before_state={
            "original_bill_id": str(original_bill.id),
            "original_invoice_number": original_bill.invoice_number,
            "original_frozen_snapshot": original_bill.frozen_snapshot,
        },
        after_state={
            "revised_bill_id": str(revised.id),
            "revised_invoice_number": revised.invoice_number,
            "version": revised.version,
            "milk_charges": f"{revised.milk_charges:.2f}",
            "total_payable": f"{revised.total_payable:.2f}",
        },
    )
    db.session.commit()

    if finalize:
        return finalize_bill(revised, actor_user_id)
    return revised


def serialize_bills_bulk(
    bills: list[MonthlyBill], *, include_items: bool = False
) -> list[dict]:
    if not bills:
        return []

    bill_ids = [b.id for b in bills]
    pdf_bill_ids = set(
        db.session.scalars(
            sa.select(InvoiceFileRecord.bill_id).where(InvoiceFileRecord.bill_id.in_(bill_ids))
        ).all()
    )
    missing_cust_ids = list(
        {
            b.customer_id
            for b in bills
            if not b.customer_snapshot
            or not (b.customer_snapshot or {}).get("full_name")
        }
    )
    cust_map: dict[uuid.UUID, tuple[str, str, str]] = {}
    if missing_cust_ids:
        cust_rows = db.session.execute(
            sa.select(
                Customer.id,
                Customer.full_name,
                Customer.customer_code,
                Customer.whatsapp_number,
            ).where(Customer.id.in_(missing_cust_ids))
        ).all()
        cust_map = {cid: (fname, code, wa) for cid, fname, code, wa in cust_rows}

    serialized: list[dict] = []
    for bill in bills:
        snap = bill.customer_snapshot or {}
        fallback = cust_map.get(bill.customer_id)
        data = {
            "id": str(bill.id),
            "invoice_number": bill.invoice_number,
            "customer_id": str(bill.customer_id),
            "customer_name": snap.get("full_name") or (fallback[0] if fallback else None),
            "customer_code": snap.get("customer_code") or (fallback[1] if fallback else None),
            "whatsapp_number": snap.get("whatsapp_number") or (fallback[2] if fallback else None),
            "billing_year": bill.billing_year,
            "billing_month": bill.billing_month,
            "version": bill.version,
            "is_current": bill.is_current,
            "parent_bill_id": str(bill.parent_bill_id) if bill.parent_bill_id else None,
            "status": bill.status,
            "total_milk_ml": bill.total_milk_ml,
            "total_litres": f"{bill.total_litres:.3f}",
            "milk_charges": f"{bill.milk_charges:.2f}",
            "previous_balance": f"{bill.previous_balance:.2f}",
            "adjustments_amount": f"{bill.adjustments_amount:.2f}",
            "payments_credited": f"{bill.payments_credited:.2f}",
            "total_payable": f"{bill.total_payable:.2f}",
            "amount_paid": f"{bill.amount_paid:.2f}",
            "balance_due": f"{bill.balance_due:.2f}",
            "payment_status": bill.payment_status,
            "due_date": bill.due_date.isoformat() if bill.due_date else None,
            "finalized_at": bill.finalized_at.isoformat() if bill.finalized_at else None,
            "has_pdf": bill.id in pdf_bill_ids,
            "notes": bill.notes,
            "created_at": bill.created_at.isoformat() if bill.created_at else None,
        }
        if include_items:
            data["customer_snapshot"] = bill.customer_snapshot
            data["business_snapshot"] = bill.business_snapshot
            data["frozen_snapshot"] = bill.frozen_snapshot
            data["items"] = [
                {
                    "id": str(item.id),
                    "delivery_date": item.delivery_date.isoformat(),
                    "morning_ml": item.morning_ml,
                    "evening_ml": item.evening_ml,
                    "total_ml": item.total_ml,
                    "morning_status": item.morning_status,
                    "evening_status": item.evening_status,
                    "applicable_price_per_litre": f"{item.applicable_price_per_litre:.2f}",
                    "daily_charge": f"{item.daily_charge:.2f}",
                }
                for item in bill.items
            ]
            data["adjustments"] = [
                {
                    "id": str(adj.id),
                    "amount": f"{adj.amount:.2f}",
                    "reason": adj.reason,
                    "created_at": adj.created_at.isoformat() if adj.created_at else None,
                }
                for adj in bill.adjustments
            ]
        serialized.append(data)
    return serialized


def serialize_bill(bill: MonthlyBill, *, include_items: bool = False) -> dict:
    return serialize_bills_bulk([bill], include_items=include_items)[0]
