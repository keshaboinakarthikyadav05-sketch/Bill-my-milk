import uuid
import sqlalchemy as sa
from sqlalchemy.orm import relationship
from extensions import db
from app.utils.timezone import utc_now

DELIVERY_SESSIONS = ("morning", "evening")
DELIVERY_STATUSES = ("delivered", "not_taken")
DELIVERY_ENTRY_TYPES = ("REGULAR", "ADD", "NOT_TAKEN")
CORRECTION_REQUEST_STATUSES = ("pending", "approved", "rejected")


class DailyConsumption(db.Model):
    __tablename__ = "daily_consumption"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
    )
    staff_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("staff_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    recorded_by_user_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=False
    )
    delivery_date = db.Column(sa.Date, nullable=False)
    session = db.Column(
        sa.Enum(*DELIVERY_SESSIONS, name="delivery_session"), nullable=False
    )
    quantity_ml = db.Column(sa.Integer, nullable=False)
    status = db.Column(
        sa.Enum(*DELIVERY_STATUSES, name="delivery_status"), nullable=False
    )
    entry_type = db.Column(sa.String(20), nullable=True)
    applicable_price_per_litre = db.Column(sa.Numeric(10, 2), nullable=False)
    amount = db.Column(sa.Numeric(12, 2), nullable=True)
    notes = db.Column(sa.String(255), nullable=True)

    is_corrected = db.Column(sa.Boolean, nullable=False, default=False)
    corrected_by_user_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=True
    )
    corrected_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    correction_reason = db.Column(sa.Text, nullable=True)

    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    customer = relationship("Customer", back_populates="consumptions")
    staff = relationship("StaffProfile", back_populates="consumptions")

    __table_args__ = (
        sa.UniqueConstraint(
            "customer_id",
            "delivery_date",
            "session",
            name="uq_daily_consumption_customer_date_session",
        ),
        sa.CheckConstraint("quantity_ml >= 0", name="non_negative_quantity_ml"),
        sa.CheckConstraint(
            "(status = 'not_taken' AND quantity_ml = 0) OR "
            "(status = 'delivered' AND quantity_ml > 0)",
            name="status_matches_quantity",
        ),
        sa.CheckConstraint(
            "entry_type IS NULL OR entry_type IN ('REGULAR', 'ADD', 'NOT_TAKEN')",
            name="valid_delivery_entry_type",
        ),
        sa.CheckConstraint(
            "amount IS NULL OR amount >= 0",
            name="non_negative_delivery_amount",
        ),
        sa.Index("ix_daily_consumption_date_session", "delivery_date", "session"),
        sa.Index("ix_daily_consumption_customer_date", "customer_id", "delivery_date"),
        sa.Index("ix_daily_consumption_staff_date", "staff_id", "delivery_date"),
    )


class CustomerCorrectionRequest(db.Model):
    __tablename__ = "customer_correction_requests"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    consumption_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("daily_consumption.id", ondelete="SET NULL"),
        nullable=True,
    )
    requested_date = db.Column(sa.Date, nullable=False, index=True)
    session = db.Column(
        sa.Enum(*DELIVERY_SESSIONS, name="delivery_session", create_type=False),
        nullable=False,
    )
    requested_status = db.Column(
        sa.Enum(*DELIVERY_STATUSES, name="delivery_status", create_type=False),
        nullable=False,
    )
    requested_quantity_ml = db.Column(sa.Integer, nullable=False)
    reason = db.Column(sa.Text, nullable=False)
    status = db.Column(
        sa.Enum(*CORRECTION_REQUEST_STATUSES, name="correction_request_status"),
        nullable=False,
        default="pending",
        index=True,
    )
    reviewed_by_user_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=True
    )
    review_notes = db.Column(sa.Text, nullable=True)
    reviewed_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    customer = relationship("Customer", back_populates="correction_requests")
    consumption = relationship("DailyConsumption")

    __table_args__ = (
        sa.CheckConstraint("requested_quantity_ml >= 0", name="non_negative_req_ml"),
        sa.CheckConstraint(
            "(requested_status = 'not_taken' AND requested_quantity_ml = 0) OR "
            "(requested_status = 'delivered' AND requested_quantity_ml > 0)",
            name="req_status_matches_quantity",
        ),
    )
