from decimal import Decimal
import uuid
import sqlalchemy as sa
from extensions import db
from app.models.billing import MonthlyBill, Payment, PaymentAllocation
from app.models.dairy import Customer
from app.services.audit_service import record_audit_log
from app.services.billing_service import (
    _allocated_sum_for_bill,
    _allocated_sum_for_opening,
    refresh_customer_bill_balances,
)
from app.utils.money import quantize_money
from app.utils.timezone import utc_now


def _next_payment_number() -> str:
    existing = db.session.scalars(
        sa.select(Payment.payment_number)
        .where(Payment.payment_number.like("PAY-%"))
        .order_by(sa.func.length(Payment.payment_number).desc(), Payment.payment_number.desc())
        .limit(25)
    ).all()
    max_seq = 0
    for pn in existing:
        if pn and pn.startswith("PAY-"):
            suffix = pn.split("-", 1)[1]
            if suffix.isdigit():
                max_seq = max(max_seq, int(suffix))
    return f"PAY-{max_seq + 1:06d}"


def record_payment(payload: dict, actor_user_id: uuid.UUID) -> Payment:
    customer = db.session.get(Customer, payload["customer_id"])
    if customer is None:
        raise ValueError("Customer not found.")

    amount = quantize_money(payload["amount"])
    if amount <= Decimal("0.00"):
        raise ValueError("Payment amount must be greater than zero.")

    target_bill = None
    if payload.get("bill_id"):
        target_bill = db.session.get(MonthlyBill, payload["bill_id"])
        if (
            target_bill is None
            or target_bill.customer_id != customer.id
            or not target_bill.is_current
        ):
            raise ValueError(
                "Target invoice does not exist, does not belong to this customer, or is superseded."
            )

    payment = Payment(
        payment_number=_next_payment_number(),
        customer_id=customer.id,
        bill_id=target_bill.id if target_bill else None,
        amount=amount,
        payment_date=payload["payment_date"],
        payment_method=payload["payment_method"],
        reference_id=(payload.get("reference_id") or "").strip() or None,
        received_by_user_id=actor_user_id,
        notes=(payload.get("notes") or "").strip() or None,
    )
    db.session.add(payment)
    db.session.flush()

    remaining = amount

    # 1. If a specific target bill was selected, allocate up to its own unpaid amount first
    if target_bill is not None:
        own_charges = quantize_money(target_bill.milk_charges) + quantize_money(
            target_bill.adjustments_amount
        )
        own_unpaid = max(
            Decimal("0.00"), own_charges - _allocated_sum_for_bill(target_bill.id)
        )
        if own_unpaid > Decimal("0.00") and remaining > Decimal("0.00"):
            take = min(own_unpaid, remaining)
            db.session.add(
                PaymentAllocation(
                    payment_id=payment.id,
                    bill_id=target_bill.id,
                    allocated_amount=take,
                )
            )
            remaining -= take
            db.session.flush()

    # 2. Allocate remaining amount FIFO: opening balance -> oldest unpaid current bills
    if remaining > Decimal("0.00"):
        opening_unpaid = max(
            Decimal("0.00"),
            quantize_money(customer.opening_balance)
            - _allocated_sum_for_opening(customer.id),
        )
        if opening_unpaid > Decimal("0.00"):
            take = min(opening_unpaid, remaining)
            db.session.add(
                PaymentAllocation(
                    payment_id=payment.id,
                    bill_id=None,
                    allocated_amount=take,
                )
            )
            remaining -= take
            db.session.flush()

    if remaining > Decimal("0.00"):
        unpaid_bills = db.session.scalars(
            sa.select(MonthlyBill)
            .where(
                MonthlyBill.customer_id == customer.id,
                MonthlyBill.is_current.is_(True),
            )
            .order_by(MonthlyBill.billing_year.asc(), MonthlyBill.billing_month.asc())
        ).all()
        for bill in unpaid_bills:
            if remaining <= Decimal("0.00"):
                break
            own_charges = quantize_money(bill.milk_charges) + quantize_money(
                bill.adjustments_amount
            )
            own_unpaid = max(
                Decimal("0.00"), own_charges - _allocated_sum_for_bill(bill.id)
            )
            if own_unpaid > Decimal("0.00"):
                take = min(own_unpaid, remaining)
                db.session.add(
                    PaymentAllocation(
                        payment_id=payment.id,
                        bill_id=bill.id,
                        allocated_amount=take,
                    )
                )
                remaining -= take
                db.session.flush()

    refresh_customer_bill_balances(customer.id)

    record_audit_log(
        action="payment.recorded",
        entity_type="payment",
        entity_id=str(payment.id),
        actor_user_id=actor_user_id,
        after_state={
            "payment_number": payment.payment_number,
            "customer_id": str(customer.id),
            "amount": f"{payment.amount:.2f}",
            "payment_method": payment.payment_method,
            "reference_id": payment.reference_id,
            "unallocated_advance": f"{remaining:.2f}",
        },
    )
    db.session.commit()
    return payment


def void_payment(payment: Payment, reason: str, actor_user_id: uuid.UUID) -> Payment:
    if payment.is_voided:
        raise ValueError("Payment is already voided.")

    before = {
        "payment_number": payment.payment_number,
        "amount": f"{payment.amount:.2f}",
        "is_voided": False,
    }
    payment.is_voided = True
    payment.void_reason = reason.strip()
    payment.voided_by_user_id = actor_user_id
    payment.voided_at = utc_now()

    db.session.execute(
        sa.delete(PaymentAllocation).where(PaymentAllocation.payment_id == payment.id)
    )
    db.session.flush()
    refresh_customer_bill_balances(payment.customer_id)

    record_audit_log(
        action="payment.voided",
        entity_type="payment",
        entity_id=str(payment.id),
        actor_user_id=actor_user_id,
        reason=payment.void_reason,
        before_state=before,
        after_state={"is_voided": True, "void_reason": payment.void_reason},
    )
    db.session.commit()
    return payment


def serialize_payments_bulk(payments: list[Payment]) -> list[dict]:
    if not payments:
        return []

    payment_ids = [p.id for p in payments]
    cust_ids = list({p.customer_id for p in payments})
    target_bill_ids = {p.bill_id for p in payments if p.bill_id is not None}

    cust_rows = db.session.execute(
        sa.select(Customer.id, Customer.full_name, Customer.customer_code).where(
            Customer.id.in_(cust_ids)
        )
    ).all()
    cust_map = {cid: (fname, code) for cid, fname, code in cust_rows}

    alloc_rows = db.session.scalars(
        sa.select(PaymentAllocation).where(PaymentAllocation.payment_id.in_(payment_ids))
    ).all()
    allocs_by_payment: dict[uuid.UUID, list[PaymentAllocation]] = {pid: [] for pid in payment_ids}
    alloc_bill_ids = set(target_bill_ids)
    for alloc in alloc_rows:
        allocs_by_payment[alloc.payment_id].append(alloc)
        if alloc.bill_id is not None:
            alloc_bill_ids.add(alloc.bill_id)

    bill_num_map: dict[uuid.UUID, str] = {}
    if alloc_bill_ids:
        bill_rows = db.session.execute(
            sa.select(MonthlyBill.id, MonthlyBill.invoice_number).where(
                MonthlyBill.id.in_(list(alloc_bill_ids))
            )
        ).all()
        bill_num_map = {bid: inv for bid, inv in bill_rows}

    serialized: list[dict] = []
    for payment in payments:
        allocs = allocs_by_payment.get(payment.id, [])
        allocated_total = sum(
            (quantize_money(a.allocated_amount) for a in allocs),
            Decimal("0.00"),
        )
        unallocated = max(Decimal("0.00"), quantize_money(payment.amount) - allocated_total)
        cinfo = cust_map.get(payment.customer_id)
        serialized.append(
            {
                "id": str(payment.id),
                "payment_number": payment.payment_number,
                "customer_id": str(payment.customer_id),
                "customer_name": cinfo[0] if cinfo else None,
                "customer_code": cinfo[1] if cinfo else None,
                "bill_id": str(payment.bill_id) if payment.bill_id else None,
                "invoice_number": bill_num_map.get(payment.bill_id) if payment.bill_id else None,
                "amount": f"{payment.amount:.2f}",
                "allocated_amount": f"{allocated_total:.2f}",
                "unallocated_amount": f"{unallocated:.2f}",
                "payment_date": payment.payment_date.isoformat(),
                "payment_method": payment.payment_method,
                "reference_id": payment.reference_id,
                "notes": payment.notes,
                "is_voided": payment.is_voided,
                "void_reason": payment.void_reason,
                "allocations": [
                    {
                        "id": str(a.id),
                        "bill_id": str(a.bill_id) if a.bill_id else None,
                        "target": bill_num_map.get(a.bill_id) if a.bill_id else "Opening Balance",
                        "allocated_amount": f"{a.allocated_amount:.2f}",
                    }
                    for a in allocs
                ],
                "created_at": payment.created_at.isoformat() if payment.created_at else None,
            }
        )
    return serialized


def serialize_payment(payment: Payment) -> dict:
    return serialize_payments_bulk([payment])[0]
