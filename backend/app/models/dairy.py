import uuid
from decimal import Decimal
import sqlalchemy as sa
from sqlalchemy.orm import relationship
from extensions import db
from app.utils.timezone import utc_now


class MilkType(db.Model):
    __tablename__ = "milk_types"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code = db.Column(sa.String(32), nullable=False, unique=True)
    name = db.Column(sa.String(80), nullable=False)
    default_price_per_litre = db.Column(sa.Numeric(10, 2), nullable=False)
    is_active = db.Column(sa.Boolean, nullable=False, default=True)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    customers = relationship("Customer", back_populates="milk_type")

    __table_args__ = (
        sa.CheckConstraint("default_price_per_litre > 0", name="positive_default_price"),
    )

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "code": self.code,
            "name": self.name,
            "default_price_per_litre": f"{self.default_price_per_litre:.2f}",
            "is_active": self.is_active,
        }


class StaffProfile(db.Model):
    __tablename__ = "staff_profiles"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    full_name = db.Column(sa.String(120), nullable=False, index=True)
    phone = db.Column(sa.String(20), nullable=False, unique=True, index=True)
    address = db.Column(sa.Text, nullable=True)
    assigned_area = db.Column(sa.String(120), nullable=True, index=True)
    joining_date = db.Column(sa.Date, nullable=False)
    is_active = db.Column(sa.Boolean, nullable=False, default=True, index=True)
    can_record_payments = db.Column(sa.Boolean, nullable=False, default=False)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    user = relationship("User", back_populates="staff_profile")
    assignments = relationship("StaffAssignment", back_populates="staff")
    consumptions = relationship("DailyConsumption", back_populates="staff")
    daily_route_items = relationship(
        "StaffDailyRouteItem",
        back_populates="staff",
        order_by="StaffDailyRouteItem.position.asc()",
        cascade="all, delete-orphan",
    )
    daily_route_runs = relationship(
        "StaffDailyRouteRun",
        back_populates="staff",
        cascade="all, delete-orphan",
    )
    daily_route_completions = relationship(
        "StaffDailyRouteCompletion",
        back_populates="staff",
        cascade="all, delete-orphan",
    )

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "user_id": str(self.user_id),
            "username": self.user.username if self.user else None,
            "email": self.user.email if self.user else None,
            "full_name": self.full_name,
            "phone": self.phone,
            "address": self.address,
            "assigned_area": self.assigned_area,
            "joining_date": self.joining_date.isoformat() if self.joining_date else None,
            "is_active": self.is_active,
            "can_record_payments": self.can_record_payments,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Customer(db.Model):
    __tablename__ = "customers"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    customer_code = db.Column(sa.String(24), nullable=False, unique=True, index=True)
    full_name = db.Column(sa.String(120), nullable=False, index=True)
    whatsapp_number = db.Column(sa.String(20), nullable=False, unique=True, index=True)
    alternate_phone = db.Column(sa.String(20), nullable=True)
    address = db.Column(sa.Text, nullable=False)
    area = db.Column(sa.String(120), nullable=True, index=True)
    milk_type_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("milk_types.id"), nullable=False, index=True
    )
    regular_milk_quantity_litres = db.Column(sa.Numeric(6, 3), nullable=True)
    service_start_date = db.Column(sa.Date, nullable=False)
    service_end_date = db.Column(sa.Date, nullable=True)
    morning_enabled = db.Column(sa.Boolean, nullable=False, default=True)
    evening_enabled = db.Column(sa.Boolean, nullable=False, default=False)
    is_active = db.Column(sa.Boolean, nullable=False, default=True, index=True)
    is_deleted = db.Column(
        sa.Boolean, nullable=False, default=False, server_default=sa.false(), index=True
    )
    deleted_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    deleted_by_user_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    deletion_reason = db.Column(sa.Text, nullable=True)
    whatsapp_opt_in = db.Column(sa.Boolean, nullable=False, default=True)
    opening_balance = db.Column(
        sa.Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    notes = db.Column(sa.Text, nullable=True)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    user = relationship(
        "User", back_populates="customer_profile", foreign_keys=[user_id]
    )
    deleted_by_user = relationship("User", foreign_keys=[deleted_by_user_id])
    milk_type = relationship("MilkType", back_populates="customers")
    assignments = relationship(
        "StaffAssignment", back_populates="customer", cascade="all, delete-orphan"
    )
    price_history = relationship(
        "MilkPriceHistory",
        back_populates="customer",
        order_by="MilkPriceHistory.effective_from.desc()",
        cascade="all, delete-orphan",
    )
    consumptions = relationship("DailyConsumption", back_populates="customer")
    bills = relationship("MonthlyBill", back_populates="customer")
    payments = relationship("Payment", back_populates="customer")
    correction_requests = relationship(
        "CustomerCorrectionRequest", back_populates="customer"
    )

    __table_args__ = (
        sa.CheckConstraint(
            "service_end_date IS NULL OR service_end_date >= service_start_date",
            name="valid_service_dates",
        ),
        sa.CheckConstraint(
            "regular_milk_quantity_litres IS NULL OR regular_milk_quantity_litres > 0",
            name="positive_regular_milk_quantity",
        ),
        sa.Index(
            "ix_customers_deleted_active_name",
            "is_deleted",
            "is_active",
            "full_name",
        ),
    )


class StaffAssignment(db.Model):
    __tablename__ = "staff_assignments"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    staff_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("staff_profiles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    assigned_by_user_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=False
    )
    effective_from = db.Column(sa.Date, nullable=False)
    effective_to = db.Column(sa.Date, nullable=True)
    is_active = db.Column(sa.Boolean, nullable=False, default=True, index=True)
    notes = db.Column(sa.String(255), nullable=True)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)

    customer = relationship("Customer", back_populates="assignments")
    staff = relationship("StaffProfile", back_populates="assignments")

    __table_args__ = (
        sa.Index(
            "uq_active_staff_assignment_per_customer",
            "customer_id",
            unique=True,
            postgresql_where=sa.text("is_active = true"),
        ),
        sa.Index(
            "ix_staff_assignments_staff_active_customer",
            "staff_id",
            "customer_id",
            postgresql_where=sa.text("is_active = true"),
        ),
    )


class MilkPriceHistory(db.Model):
    __tablename__ = "milk_price_history"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    price_per_litre = db.Column(sa.Numeric(10, 2), nullable=False)
    effective_from = db.Column(sa.Date, nullable=False, index=True)
    effective_to = db.Column(sa.Date, nullable=True)
    created_by_user_id = db.Column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=False
    )
    reason = db.Column(sa.String(255), nullable=True)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)

    customer = relationship("Customer", back_populates="price_history")

    __table_args__ = (
        sa.UniqueConstraint(
            "customer_id", "effective_from", name="uq_price_customer_effective_from"
        ),
        sa.CheckConstraint("price_per_litre > 0", name="positive_milk_price"),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="valid_price_effective_range",
        ),
        sa.Index(
            "uq_open_price_per_customer",
            "customer_id",
            unique=True,
            postgresql_where=sa.text("effective_to IS NULL"),
        ),
        sa.Index("ix_milk_price_customer_from", "customer_id", "effective_from"),
    )

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "customer_id": str(self.customer_id),
            "price_per_litre": f"{self.price_per_litre:.2f}",
            "effective_from": self.effective_from.isoformat(),
            "effective_to": self.effective_to.isoformat() if self.effective_to else None,
            "reason": self.reason,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class StaffDailyRouteItem(db.Model):
    """Persistent regular daily route sequence configured per delivery staff member."""

    __tablename__ = "staff_daily_route_items"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    staff_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("staff_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    customer_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    position = db.Column(sa.Integer, nullable=False)
    notes = db.Column(sa.String(255), nullable=True)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    staff = relationship("StaffProfile", back_populates="daily_route_items")
    customer = relationship("Customer")

    __table_args__ = (
        sa.UniqueConstraint("staff_id", "customer_id", name="uq_staff_route_staff_customer"),
        sa.UniqueConstraint("staff_id", "position", name="uq_staff_route_staff_position"),
        sa.CheckConstraint("position >= 1", name="positive_route_position"),
    )


class StaffDailyRouteRun(db.Model):
    """Daily route session tracking for a working date (Asia/Kolkata) separate from saved order."""

    __tablename__ = "staff_daily_route_runs"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    staff_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("staff_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    route_date = db.Column(sa.Date, nullable=False, index=True)
    status = db.Column(sa.String(20), nullable=False, default="in_progress")
    started_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    completed_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    staff = relationship("StaffProfile", back_populates="daily_route_runs")

    __table_args__ = (
        sa.UniqueConstraint("staff_id", "route_date", name="uq_staff_route_run_staff_date"),
        sa.CheckConstraint(
            "status IN ('not_started', 'in_progress', 'completed')",
            name="valid_route_run_status",
        ),
    )


class StaffDailyRouteCompletion(db.Model):
    """Per-customer daily route stop completion separate from the permanent route order."""

    __tablename__ = "staff_daily_route_completions"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    staff_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("staff_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    customer_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    route_date = db.Column(sa.Date, nullable=False, index=True)
    is_completed = db.Column(sa.Boolean, nullable=False, default=True)
    completed_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    completed_by_user_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes = db.Column(sa.String(255), nullable=True)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    staff = relationship("StaffProfile", back_populates="daily_route_completions")
    customer = relationship("Customer")

    __table_args__ = (
        sa.UniqueConstraint(
            "staff_id",
            "customer_id",
            "route_date",
            name="uq_staff_route_completion_staff_cust_date",
        ),
        sa.Index("ix_staff_route_completion_staff_date", "staff_id", "route_date"),
    )
