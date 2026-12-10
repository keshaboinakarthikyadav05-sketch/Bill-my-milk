from datetime import timezone as dt_tz
from functools import wraps
import uuid
import sqlalchemy as sa
from flask import g
from flask_jwt_extended import get_jwt, get_jwt_identity, verify_jwt_in_request
from sqlalchemy.orm import joinedload
from extensions import db
from app.models.dairy import StaffAssignment, StaffProfile
from app.models.user import User, UserSession
from app.utils.responses import error_response
from app.utils.timezone import utc_now


def _load_authenticated_user(allow_password_change_pending: bool = False):
    verify_jwt_in_request()
    identity = get_jwt_identity()
    claims = get_jwt()

    try:
        user_uuid = uuid.UUID(str(identity))
    except ValueError:
        return None, error_response("Invalid authentication token.", 401, "INVALID_TOKEN")

    cached_user = getattr(g, "_jwt_user", None)
    if cached_user is not None and cached_user.id == user_uuid:
        user = cached_user
    else:
        user = db.session.scalar(
            sa.select(User)
            .options(
                joinedload(User.customer_profile),
                joinedload(User.staff_profile),
                joinedload(User.creator),
            )
            .where(User.id == user_uuid)
        )
    if user is None:
        return None, error_response(
            "User account is inactive or no longer exists.", 401, "ACCOUNT_INACTIVE"
        )
    if user.role == "customer" and user.customer_profile and user.customer_profile.is_deleted:
        return None, error_response(
            "This customer account has been archived.", 401, "ACCOUNT_ARCHIVED"
        )
    if not user.is_active:
        return None, error_response(
            "User account is inactive or no longer exists.", 401, "ACCOUNT_INACTIVE"
        )

    session_id = claims.get("session_id")
    if session_id:
        try:
            session_uuid = uuid.UUID(str(session_id))
        except ValueError:
            return None, error_response("Invalid session token.", 401, "INVALID_TOKEN")
        cached_session = getattr(g, "_jwt_session", None)
        if cached_session is not None and cached_session.id == session_uuid:
            session = cached_session
        else:
            session = db.session.get(UserSession, session_uuid)
        if session is None or session.revoked_at is not None:
            return None, error_response(
                "Session has been revoked. Please log in again.", 401, "SESSION_REVOKED"
            )
        expires_at = session.expires_at
        if expires_at is not None:
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=dt_tz.utc)
            if expires_at <= utc_now():
                return None, error_response(
                    "Session has expired. Please log in again.", 401, "SESSION_EXPIRED"
                )

    if user.must_change_password and not allow_password_change_pending:
        return None, error_response(
            "Password change required before accessing this resource.",
            403,
            "PASSWORD_CHANGE_REQUIRED",
        )

    g.current_user = user
    return user, None


def auth_required(allow_password_change_pending: bool = False):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            _, err = _load_authenticated_user(
                allow_password_change_pending=allow_password_change_pending
            )
            if err is not None:
                return err
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def role_required(*roles: str, allow_password_change_pending: bool = False):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user, err = _load_authenticated_user(
                allow_password_change_pending=allow_password_change_pending
            )
            if err is not None:
                return err
            if user.role not in roles:
                return error_response(
                    "You do not have permission to perform this action.",
                    403,
                    "FORBIDDEN",
                )
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def get_current_staff_profile(user: User) -> StaffProfile | None:
    if user.role != "staff":
        return None
    if user.staff_profile is not None:
        return user.staff_profile
    return db.session.scalar(
        sa.select(StaffProfile).where(StaffProfile.user_id == user.id)
    )


def staff_has_customer_access(staff_profile: StaffProfile, customer_id: uuid.UUID) -> bool:
    assignment = db.session.scalar(
        sa.select(StaffAssignment.id).where(
            StaffAssignment.staff_id == staff_profile.id,
            StaffAssignment.customer_id == customer_id,
            StaffAssignment.is_active.is_(True),
        )
    )
    return assignment is not None
