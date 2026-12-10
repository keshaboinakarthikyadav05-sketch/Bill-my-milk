import uuid
import sqlalchemy as sa
from flask import request
from extensions import db
from app.models.dairy import Customer, StaffProfile
from app.models.user import ManagerActivityLog, User, UserSession
from app.services.audit_service import record_audit_log
from app.utils.passwords import (
    generate_secure_temp_password,
    hash_password,
    validate_password_strength,
)
from app.utils.responses import paginate_query
from app.utils.timezone import utc_now
from app.utils.validators import is_valid_phone, normalize_phone, phone_lookup_variants


def _client_ip() -> str | None:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.remote_addr or "")[:64] or None


def record_manager_activity(
    *,
    action: str,
    manager_user_id: uuid.UUID | None,
    target_admin_user_id: uuid.UUID | None = None,
    details: dict | None = None,
    reason: str | None = None,
) -> ManagerActivityLog:
    entry = ManagerActivityLog(
        manager_user_id=manager_user_id,
        action=action,
        target_admin_user_id=target_admin_user_id,
        details=details,
        ip_address=_client_ip(),
    )
    db.session.add(entry)
    record_audit_log(
        action=f"manager.{action}",
        entity_type="user",
        entity_id=str(target_admin_user_id or manager_user_id or "manager"),
        actor_user_id=manager_user_id,
        actor_role="manager",
        reason=reason,
        after_state=details,
    )
    return entry


def get_manager_dashboard_summary() -> dict:
    total_admins = (
        db.session.scalar(sa.select(sa.func.count(User.id)).where(User.role == "admin"))
        or 0
    )
    active_admins = (
        db.session.scalar(
            sa.select(sa.func.count(User.id)).where(
                User.role == "admin", User.is_active.is_(True)
            )
        )
        or 0
    )
    inactive_admins = total_admins - active_admins
    recent_logs = db.session.scalars(
        sa.select(ManagerActivityLog)
        .order_by(ManagerActivityLog.created_at.desc())
        .limit(10)
    ).all()
    return {
        "stats": {
            "total_admins": int(total_admins),
            "active_admins": int(active_admins),
            "inactive_admins": int(inactive_admins),
        },
        "recent_activities": [serialize_manager_activity(l) for l in recent_logs],
    }


def list_admin_accounts(
    *, search: str = "", status: str = "all", page: int = 1, per_page: int = 20
) -> tuple[list[dict], dict]:
    query = db.session.query(User).filter(User.role == "admin")
    if status == "active":
        query = query.filter(User.is_active.is_(True))
    elif status == "inactive":
        query = query.filter(User.is_active.is_(False))

    if search:
        like = f"%{search}%"
        query = query.filter(
            sa.or_(
                User.display_name.ilike(like),
                User.username.ilike(like),
                User.email.ilike(like),
                User.mobile_number.ilike(like),
            )
        )

    query = query.order_by(User.created_at.desc())
    items, meta = paginate_query(query, page=page, per_page=per_page)
    return [u.to_safe_dict() for u in items], meta


def create_admin_by_manager(payload: dict, manager_user_id: uuid.UUID) -> User:
    full_name = payload["full_name"].strip()
    username = payload["username"].strip()
    email = payload["email"].strip().lower()
    mobile_number = normalize_phone(payload["mobile_number"])

    if not is_valid_phone(mobile_number):
        raise ValueError("Mobile number must contain 10 to 15 digits.")

    valid_pw, err_msg = validate_password_strength(payload["password"])
    if not valid_pw:
        raise ValueError(err_msg or "Password does not meet security requirements.")

    dup_username = db.session.scalar(
        sa.select(User).where(sa.func.lower(User.username) == username.lower())
    )
    if dup_username is not None:
        raise ValueError(f"Username '{username}' is already registered.")

    dup_email = db.session.scalar(
        sa.select(User).where(sa.func.lower(User.email) == email.lower())
    )
    if dup_email is not None:
        raise ValueError(f"Email '{email}' is already registered.")

    variants = phone_lookup_variants(mobile_number)
    if variants:
        dup_phone_user = db.session.scalar(
            sa.select(User)
            .outerjoin(StaffProfile, StaffProfile.user_id == User.id)
            .outerjoin(Customer, Customer.user_id == User.id)
            .where(
                sa.or_(
                    User.mobile_number.in_(variants),
                    StaffProfile.phone.in_(variants),
                    Customer.whatsapp_number.in_(variants),
                )
            )
        )
        if dup_phone_user is not None:
            raise ValueError("This mobile number is already registered with another account.")

    admin = User(
        username=username,
        display_name=full_name,
        email=email,
        mobile_number=mobile_number,
        role="admin",
        password_hash=hash_password(payload["password"]),
        must_change_password=bool(payload.get("require_change_on_login", True)),
        is_active=bool(payload.get("is_active", True)),
        created_by=manager_user_id,
    )
    db.session.add(admin)
    db.session.flush()

    record_manager_activity(
        action="admin_created",
        manager_user_id=manager_user_id,
        target_admin_user_id=admin.id,
        details={
            "full_name": admin.display_name,
            "username": admin.username,
            "email": admin.email,
            "mobile_number": admin.mobile_number,
            "is_active": admin.is_active,
            "must_change_password": admin.must_change_password,
        },
        reason="Administrator created via Manager Portal",
    )
    db.session.commit()
    return admin


def set_admin_active_status(
    admin: User, *, is_active: bool, manager_user_id: uuid.UUID
) -> User:
    if admin.role != "admin":
        raise ValueError("Target user is not an administrator account.")

    now = utc_now()
    if not is_active:
        admin.is_active = False
        db.session.execute(
            sa.update(UserSession)
            .where(UserSession.user_id == admin.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        action = "admin_deactivated"
    else:
        admin.is_active = True
        admin.failed_login_attempts = 0
        admin.locked_until = None
        action = "admin_activated"

    record_manager_activity(
        action=action,
        manager_user_id=manager_user_id,
        target_admin_user_id=admin.id,
        details={
            "username": admin.username,
            "full_name": admin.display_name,
            "is_active": admin.is_active,
        },
    )
    db.session.commit()
    return admin


def reset_admin_password_by_manager(
    admin: User,
    *,
    manager_user_id: uuid.UUID,
    new_password: str | None = None,
    require_change_on_login: bool = True,
) -> tuple[User, str]:
    if admin.role != "admin":
        raise ValueError("Target user is not an administrator account.")

    if new_password:
        valid_pw, err_msg = validate_password_strength(new_password)
        if not valid_pw:
            raise ValueError(err_msg or "Weak password.")
        temp_pw = new_password
    else:
        temp_pw = generate_secure_temp_password(12)

    now = utc_now()
    admin.password_hash = hash_password(temp_pw)
    admin.must_change_password = bool(require_change_on_login)
    admin.password_changed_at = now
    admin.failed_login_attempts = 0
    admin.locked_until = None

    db.session.execute(
        sa.update(UserSession)
        .where(UserSession.user_id == admin.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )

    record_manager_activity(
        action="admin_password_reset",
        manager_user_id=manager_user_id,
        target_admin_user_id=admin.id,
        details={
            "username": admin.username,
            "require_change_on_login": admin.must_change_password,
        },
        reason="Administrator password reset initiated by Manager",
    )
    db.session.commit()
    return admin, temp_pw


def serialize_manager_activity(log: ManagerActivityLog) -> dict:
    return {
        "id": str(log.id),
        "manager_user_id": str(log.manager_user_id) if log.manager_user_id else None,
        "manager_name": log.manager_user.display_name if log.manager_user else None,
        "manager_username": log.manager_user.username if log.manager_user else None,
        "action": log.action,
        "target_admin_user_id": (
            str(log.target_admin_user_id) if log.target_admin_user_id else None
        ),
        "target_admin_name": (
            log.target_admin_user.display_name if log.target_admin_user else None
        ),
        "target_admin_username": (
            log.target_admin_user.username if log.target_admin_user else None
        ),
        "details": log.details,
        "ip_address": log.ip_address,
        "created_at": log.created_at.isoformat() if log.created_at else None,
    }
