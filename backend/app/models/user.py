import uuid
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import relationship
from extensions import db
from app.utils.timezone import utc_now

USER_ROLES = ("manager", "admin", "staff", "customer")

JSON_VARIANT = sa.JSON().with_variant(
    postgresql.JSONB(astext_type=sa.Text()), "postgresql"
)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    username = db.Column(sa.String(80), nullable=False)
    display_name = db.Column(sa.String(120), nullable=False)
    email = db.Column(sa.String(160), nullable=True, index=True)
    mobile_number = db.Column(sa.String(20), nullable=True, index=True)
    role = db.Column(sa.Enum(*USER_ROLES, name="user_role"), nullable=False, index=True)
    password_hash = db.Column(sa.String(255), nullable=False)
    must_change_password = db.Column(sa.Boolean, nullable=False, default=True)
    is_active = db.Column(sa.Boolean, nullable=False, default=True, index=True)
    created_by = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    failed_login_attempts = db.Column(sa.Integer, nullable=False, default=0)
    locked_until = db.Column(sa.DateTime(timezone=True), nullable=True)
    last_login_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    password_changed_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    google_sub = db.Column(sa.String(128), nullable=True)
    google_linked_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    sessions = relationship(
        "UserSession", back_populates="user", cascade="all, delete-orphan", lazy="dynamic"
    )
    creator = relationship(
        "User", remote_side=[id], foreign_keys=[created_by]
    )
    staff_profile = relationship("StaffProfile", back_populates="user", uselist=False)
    customer_profile = relationship(
        "Customer",
        back_populates="user",
        uselist=False,
        foreign_keys="Customer.user_id",
    )

    __table_args__ = (
        sa.Index("uq_users_username_lower", sa.func.lower(username), unique=True),
        sa.Index(
            "uq_users_email_lower",
            sa.func.lower(email),
            unique=True,
            postgresql_where=email.isnot(None),
        ),
        sa.Index(
            "uq_users_google_sub",
            "google_sub",
            unique=True,
            postgresql_where=google_sub.isnot(None),
        ),
    )

    @property
    def full_name(self) -> str:
        return self.display_name

    @full_name.setter
    def full_name(self, value: str) -> None:
        self.display_name = value

    def to_safe_dict(self) -> dict:
        return {
            "id": str(self.id),
            "username": self.username,
            "display_name": self.display_name,
            "full_name": self.display_name,
            "email": self.email,
            "mobile_number": self.mobile_number,
            "role": self.role,
            "must_change_password": self.must_change_password,
            "is_active": self.is_active,
            "created_by": str(self.created_by) if self.created_by else None,
            "created_by_name": self.creator.display_name if self.creator else None,
            "google_linked": bool(self.google_sub),
            "google_linked_at": (
                self.google_linked_at.isoformat() if self.google_linked_at else None
            ),
            "last_login_at": self.last_login_at.isoformat() if self.last_login_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class UserSession(db.Model):
    __tablename__ = "user_sessions"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    refresh_jti = db.Column(sa.String(64), nullable=False, unique=True, index=True)
    previous_refresh_jti = db.Column(sa.String(64), nullable=True, index=True)
    access_jti = db.Column(sa.String(64), nullable=True, index=True)
    previous_access_jti = db.Column(sa.String(64), nullable=True, index=True)
    rotated_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    last_seen_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    expires_at = db.Column(sa.DateTime(timezone=True), nullable=False)
    revoked_at = db.Column(sa.DateTime(timezone=True), nullable=True)
    ip_address = db.Column(sa.String(64), nullable=True)
    user_agent = db.Column(sa.String(255), nullable=True)
    created_at = db.Column(sa.DateTime(timezone=True), nullable=False, default=utc_now)

    user = relationship("User", back_populates="sessions")

    __table_args__ = (
        sa.Index(
            "ix_user_sessions_active_user",
            "user_id",
            postgresql_where=sa.text("revoked_at IS NULL"),
        ),
    )


class ManagerActivityLog(db.Model):
    __tablename__ = "manager_activity_logs"

    id = db.Column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    manager_user_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action = db.Column(sa.String(80), nullable=False, index=True)
    target_admin_user_id = db.Column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    details = db.Column(JSON_VARIANT, nullable=True)
    ip_address = db.Column(sa.String(64), nullable=True)
    created_at = db.Column(
        sa.DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )

    manager_user = relationship("User", foreign_keys=[manager_user_id])
    target_admin_user = relationship("User", foreign_keys=[target_admin_user_id])
