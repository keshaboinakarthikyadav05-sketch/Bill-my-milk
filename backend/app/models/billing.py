import uuid
from decimal import Decimal
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import relationship
from extensions import db
from app.utils.timezone import utc_now

BILL_STATUSES = ("draft", "finalized", "revised", "adjusted")
BILL_PAYMENT_STATUSES = ("pending", "partially_paid", "paid", "overdue")
PAYMENT_METHODS = ("cash", "upi", "bank_transfer", "other")

JSON_VARIANT = sa.JSON().with_variant(
    postgresql.JSONB(astext_type=sa.Text()), "postgresql"
)


class MonthlyBill(db.Model):
    __tablename__ = "monthly_bills"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_number = db.Column(sa.String(40), nullable=False, unique=True, index=True)
    customer_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    billing_year = db.Column(sa.Integer, nullable=False)
    billing_month = db.Column(sa.Integer, nullable=False)
    version = db.Column(sa.Integer, nullable=False, default=1)
    is_current = db.Column(sa.Boolean, nullable=False, default=True, index=True)
    parent_bill_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("monthly_bills.id"), nullable=True
    )
    status = db.Column(
        sa.Enum(*BILL_STATUSES, name="bill_status"),
        nullable=False,
        default="draft",
        index=True,
    )

    total_milk_ml = db.Column(sa.Integer, nullable=False, default=0)
    total_litres = db.Column(sa.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    milk_charges = db.Column(sa.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    previous_balance = db.Column(sa.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    adjustments_amount = db.Column(sa.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    payments_credited = db.Column(sa.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    total_payable = db.Column(sa.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    amount_paid = db.Column(sa.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    balance_due = db.Column(sa.Numeric(12, 2), nullable=False, default=Decimal("0.00"))

    payment_status = db.Column(
        sa.Enum(*BILL_PAYMENT_STATUSES, name="bill_payment_status"),
        nullable=False,
        default="pending",
        index=True,
    )
    due_date = db.Column(sa.Date, nullable=False)
    finalized_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    finalized_by_user_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=True
    )
    customer_snapshot = db.Column(JSON_VARIANT, nullable=True)
    business_snapshot = db.Column(JSON_VARIANT, nullable=True)
    frozen_snapshot = db.Column(JSON_VARIANT, nullable=True)
    notes = db.Column(sa.Text, nullable=True)

    created_by_user_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=False
    )
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    customer = relationship("Customer", back_populates="bills")
    items = relationship(
        "BillItem",
        back_populates="bill",
        order_by="BillItem.delivery_date.asc()",
        cascade="all, delete-orphan",
    )
    adjustments = relationship(
        "BillAdjustment",
        back_populates="bill",
        order_by="BillAdjustment.created_at.asc()",
        cascade="all, delete-orphan",
    )
    allocations = relationship(
        "PaymentAllocation", back_populates="bill", cascade="all, delete-orphan"
    )
    invoice_file = relationship(
        "InvoiceFileRecord", back_populates="bill", uselist=False, cascade="all, delete-orphan"
    )
    parent_bill = relationship("MonthlyBill", remote_side=[id])

    __table_args__ = (
        sa.CheckConstraint(
            "billing_month >= 1 AND billing_month <= 12", name="valid_billing_month"
        ),
        sa.CheckConstraint("version >= 1", name="positive_bill_version"),
        sa.Index(
            "uq_current_bill_customer_period",
            "customer_id",
            "billing_year",
            "billing_month",
            unique=True,
            postgresql_where=sa.text("is_current = true"),
        ),
        sa.Index("ix_monthly_bills_period_status", "billing_year", "billing_month", "payment_status"),
        sa.Index(
            "ix_monthly_bills_customer_current_period",
            "customer_id",
            "is_current",
            "billing_year",
            "billing_month",
        ),
        sa.Index(
            "ix_monthly_bills_current_created",
            "created_at",
            postgresql_where=sa.text("is_current = true"),
        ),
    )


class BillItem(db.Model):
    __tablename__ = "bill_items"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    bill_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("monthly_bills.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    delivery_date = db.Column(sa.Date, nullable=False)
    morning_ml = db.Column(sa.Integer, nullable=False, default=0)
    evening_ml = db.Column(sa.Integer, nullable=False, default=0)
    total_ml = db.Column(sa.Integer, nullable=False, default=0)
    morning_status = db.Column(sa.String(20), nullable=True)
    evening_status = db.Column(sa.String(20), nullable=True)
    applicable_price_per_litre = db.Column(sa.Numeric(10, 2), nullable=False)
    daily_charge = db.Column(sa.Numeric(12, 2), nullable=False)

    bill = relationship("MonthlyBill", back_populates="items")

    __table_args__ = (
        sa.UniqueConstraint("bill_id", "delivery_date", name="uq_bill_item_bill_date"),
    )


class BillAdjustment(db.Model):
    __tablename__ = "bill_adjustments"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    bill_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("monthly_bills.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    amount = db.Column(sa.Numeric(12, 2), nullable=False)
    reason = db.Column(sa.Text, nullable=False)
    created_by_user_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=False
    )
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)

    bill = relationship("MonthlyBill", back_populates="adjustments")


class Payment(db.Model):
    __tablename__ = "payments"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    payment_number = db.Column(sa.String(40), nullable=False, unique=True, index=True)
    customer_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    bill_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("monthly_bills.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    amount = db.Column(sa.Numeric(12, 2), nullable=False)
    payment_date = db.Column(sa.Date, nullable=False, index=True)
    payment_method = db.Column(
        sa.Enum(*PAYMENT_METHODS, name="payment_method"), nullable=False
    )
    reference_id = db.Column(sa.String(100), nullable=True)
    received_by_user_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=False
    )
    notes = db.Column(sa.Text, nullable=True)
    is_voided = db.Column(sa.Boolean, nullable=False, default=False, index=True)
    void_reason = db.Column(sa.Text, nullable=True)
    voided_by_user_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=True
    )
    voided_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    customer = relationship("Customer", back_populates="payments")
    target_bill = relationship("MonthlyBill", foreign_keys=[bill_id])
    allocations = relationship(
        "PaymentAllocation", back_populates="payment", cascade="all, delete-orphan"
    )

    __table_args__ = (
        sa.CheckConstraint("amount > 0", name="positive_payment_amount"),
        sa.Index("ix_payments_customer_voided", "customer_id", "is_voided"),
        sa.Index(
            "ix_payments_active_date_created",
            "payment_date",
            "created_at",
            postgresql_where=sa.text("is_voided = false"),
        ),
    )


class PaymentAllocation(db.Model):
    __tablename__ = "payment_allocations"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    payment_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("payments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    bill_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("monthly_bills.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    allocated_amount = db.Column(sa.Numeric(12, 2), nullable=False)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)

    payment = relationship("Payment", back_populates="allocations")
    bill = relationship("MonthlyBill", back_populates="allocations")

    __table_args__ = (
        sa.CheckConstraint("allocated_amount > 0", name="positive_allocated_amount"),
    )


class InvoiceFileRecord(db.Model):
    __tablename__ = "invoice_file_records"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    bill_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("monthly_bills.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    storage_backend = db.Column(sa.String(32), nullable=False)
    object_key = db.Column(sa.String(500), nullable=False)
    file_name = db.Column(sa.String(255), nullable=False)
    content_type = db.Column(sa.String(100), nullable=False, default="application/pdf")
    file_size_bytes = db.Column(sa.Integer, nullable=False)
    sha256_checksum = db.Column(sa.String(64), nullable=False)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    bill = relationship("MonthlyBill", back_populates="invoice_file")


class StoredFile(db.Model):
    """PostgreSQL-backed private binary storage for generated PDF invoices and documents."""

    __tablename__ = "stored_files"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    object_key = db.Column(sa.String(500), nullable=False, unique=True, index=True)
    content_type = db.Column(sa.String(100), nullable=False, default="application/pdf")
    file_size_bytes = db.Column(sa.Integer, nullable=False)
    sha256_checksum = db.Column(sa.String(64), nullable=False)
    content = db.Column(sa.LargeBinary, nullable=False)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    __table_args__ = (
        sa.CheckConstraint("file_size_bytes > 0", name="positive_stored_file_size"),
    )
