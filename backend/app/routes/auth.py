from datetime import timedelta, timezone as dt_tz
import hmac
import uuid
import sqlalchemy as sa
from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy.orm import joinedload
from flask_jwt_extended import (
    create_access_token,
    create_refresh_token,
    get_csrf_token,
    get_jti,
    get_jwt,
    get_jwt_identity,
    jwt_required,
    set_refresh_cookies,
    unset_jwt_cookies,
)
from extensions import db, limiter
from app.models.dairy import Customer, StaffProfile
from app.models.user import ManagerActivityLog, User, UserSession
from app.permissions.decorators import auth_required
from app.schemas import validate_payload
from app.schemas.auth import (
    AdminSetupSchema,
    ChangePasswordSchema,
    GoogleAuthSchema,
    LoginSchema,
)
from app.schemas.manager import ManagerRecoveryRequestSchema
from app.services.audit_service import record_audit_log
from app.services.bootstrap_service import (
    ensure_default_milk_types,
    ensure_default_settings,
)
from app.services.google_auth_service import (
    GoogleAuthError,
    authenticate_with_google,
    link_google_account_for_user,
)
from app.utils.validators import (
    is_valid_email,
    normalize_email,
    validate_login_whatsapp_number,
)
from app.utils.passwords import (
    hash_password,
    needs_rehash,
    validate_password_strength,
    verify_password,
)
from app.utils.responses import error_response, success_response
from app.utils.timezone import utc_now

auth_bp = Blueprint("auth", __name__, url_prefix="/api/v1/auth")


def _client_ip() -> str | None:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.remote_addr or "")[:64] or None


def _as_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=dt_tz.utc)
    return dt


def _issue_session_tokens(
    user: User, existing_session: UserSession | None = None
) -> tuple[str, str, str, UserSession]:
    now = utc_now()
    refresh_delta = current_app.config["JWT_REFRESH_TOKEN_EXPIRES"]
    if existing_session is None:
        session = UserSession(
            user_id=user.id,
            refresh_jti=uuid.uuid4().hex,
            expires_at=now + refresh_delta,
            last_seen_at=now,
            ip_address=_client_ip(),
            user_agent=(request.headers.get("User-Agent") or "")[:255] or None,
        )
        db.session.add(session)
        db.session.flush()
    else:
        session = existing_session
        session.previous_refresh_jti = session.refresh_jti
        session.previous_access_jti = session.access_jti
        session.rotated_at = now
        session.last_seen_at = now
        session.expires_at = now + refresh_delta
        session.ip_address = _client_ip() or session.ip_address

    claims = {"role": user.role, "session_id": str(session.id)}
    access_token = create_access_token(
        identity=str(user.id), additional_claims=claims
    )
    refresh_token = create_refresh_token(
        identity=str(user.id), additional_claims=claims
    )
    session.access_jti = get_jti(access_token)
    session.refresh_jti = get_jti(refresh_token)
    csrf_token = get_csrf_token(refresh_token)
    return access_token, refresh_token, csrf_token, session


def _build_user_context(user: User) -> dict:
    data = user.to_safe_dict()
    if user.role == "staff" and user.staff_profile:
        data["staff_profile"] = {
            "id": str(user.staff_profile.id),
            "full_name": user.staff_profile.full_name,
            "phone": user.staff_profile.phone,
            "assigned_area": user.staff_profile.assigned_area,
            "can_record_payments": user.staff_profile.can_record_payments,
        }
    elif user.role == "customer" and user.customer_profile:
        data["customer_profile"] = {
            "id": str(user.customer_profile.id),
            "customer_code": user.customer_profile.customer_code,
            "full_name": user.customer_profile.full_name,
            "whatsapp_number": user.customer_profile.whatsapp_number,
        }
    return data


def _resolve_user_for_login(
    raw_identifier: str, *, identifier_type: str | None = None
) -> tuple[User | None, tuple | None]:
    ident = raw_identifier.strip()
    base_query = sa.select(User).options(
        joinedload(User.customer_profile),
        joinedload(User.staff_profile),
        joinedload(User.creator),
    )

    if identifier_type == "username":
        if "@" in ident:
            return None, error_response(
                "Please enter your username, not an email address. Select Email Address to log in using your email.",
                422,
                "INVALID_USERNAME",
            )
        matches = list(
            db.session.scalars(
                base_query.where(sa.func.lower(User.username) == ident.lower())
            ).all()
        )
    elif identifier_type == "email":
        if not is_valid_email(ident):
            return None, error_response(
                "Please enter a valid email address.",
                422,
                "INVALID_EMAIL",
            )
        email_lower = normalize_email(ident)
        matches = list(
            db.session.scalars(
                base_query.where(
                    User.email.isnot(None),
                    sa.func.lower(User.email) == email_lower,
                )
            ).all()
        )
    elif identifier_type == "whatsapp":
        _, variants, phone_err = validate_login_whatsapp_number(ident)
        if phone_err:
            return None, error_response(phone_err, 422, "INVALID_PHONE")
        matches = list(
            db.session.scalars(
                base_query.outerjoin(StaffProfile, StaffProfile.user_id == User.id)
                .outerjoin(Customer, Customer.user_id == User.id)
                .where(
                    sa.or_(
                        User.mobile_number.in_(variants),
                        StaffProfile.phone.in_(variants),
                        Customer.whatsapp_number.in_(variants),
                    )
                )
                .distinct()
            ).all()
        )
    else:
        ident_lower = ident.lower()
        matches = list(
            db.session.scalars(
                base_query.where(
                    sa.or_(
                        sa.func.lower(User.username) == ident_lower,
                        sa.and_(
                            User.email.isnot(None),
                            sa.func.lower(User.email) == ident_lower,
                        ),
                    )
                )
            ).all()
        )

    if len(matches) > 1:
        return None, error_response(
            "Multiple accounts match this identifier. Please sign in with your username or contact your administrator.",
            409,
            "AMBIGUOUS_IDENTIFIER",
        )
    return (matches[0] if matches else None), None


def _authenticate_user_for_login(
    username_or_email: str,
    password: str,
    *,
    identifier_type: str | None = None,
    portal: str | None = None,
):
    user, lookup_err = _resolve_user_for_login(
        username_or_email, identifier_type=identifier_type
    )
    if lookup_err is not None:
        return None, lookup_err
    now = utc_now()

    if user is None:
        return None, error_response(
            "Invalid credentials. Please check your login details and try again.",
            401,
            "INVALID_CREDENTIALS",
        )

    if portal == "manager" and user.role != "manager":
        record_audit_log(
            action="auth.manager_portal_denied",
            entity_type="user",
            entity_id=str(user.id),
            actor_user_id=user.id,
            actor_role=user.role,
            reason="Non-manager attempted to access Manager Portal login",
        )
        db.session.commit()
        return None, error_response(
            "Only authorized Manager accounts can sign in to the Manager Portal.",
            403,
            "FORBIDDEN",
        )

    if portal == "standard" and user.role == "manager":
        return None, error_response(
            "Manager accounts must sign in through the dedicated Manager Login page.",
            403,
            "MANAGER_PORTAL_REQUIRED",
        )

    if (
        user.role == "customer"
        and user.customer_profile
        and user.customer_profile.is_deleted
    ):
        return None, error_response(
            "This customer account has been archived. Contact the administrator.",
            403,
            "ACCOUNT_ARCHIVED",
        )
    if not user.is_active:
        return None, error_response(
            "This account has been deactivated. Contact your administrator or manager.",
            403,
            "ACCOUNT_INACTIVE",
        )

    locked_until = user.locked_until
    if locked_until is not None:
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=dt_tz.utc)
        if locked_until > now:
            return None, error_response(
                "Account temporarily locked due to repeated failed login attempts. Please try again later.",
                423,
                "ACCOUNT_LOCKED",
                details={"locked_until": locked_until.isoformat()},
            )

    if not verify_password(user.password_hash, password):
        user.failed_login_attempts += 1
        max_attempts = current_app.config.get("LOGIN_MAX_ATTEMPTS", 5)
        lock_minutes = current_app.config.get("LOGIN_LOCKOUT_MINUTES", 15)
        if user.failed_login_attempts >= max_attempts:
            user.locked_until = now + timedelta(minutes=lock_minutes)
            record_audit_log(
                action="auth.account_locked",
                entity_type="user",
                entity_id=str(user.id),
                actor_user_id=user.id,
                actor_role=user.role,
                reason=f"Exceeded {max_attempts} consecutive failed login attempts",
            )
        db.session.commit()
        return None, error_response(
            "Invalid username or password.", 401, "INVALID_CREDENTIALS"
        )

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    access_token, refresh_token, csrf_token, _ = _issue_session_tokens(user)
    record_audit_log(
        action="auth.login" if portal != "manager" else "auth.manager_login",
        entity_type="user",
        entity_id=str(user.id),
        actor_user_id=user.id,
        actor_role=user.role,
    )
    if user.role == "manager":
        db.session.add(
            ManagerActivityLog(
                manager_user_id=user.id,
                action="manager_login",
                details={"username": user.username},
                ip_address=_client_ip(),
            )
        )
    db.session.commit()

    resp = jsonify(
        {
            "success": True,
            "data": {
                "access_token": access_token,
                "csrf_token": csrf_token,
                "must_change_password": user.must_change_password,
                "user": _build_user_context(user),
            },
        }
    )
    set_refresh_cookies(resp, refresh_token)
    return resp, None


@auth_bp.post("/login")
@limiter.limit("15 per minute")
def login():
    data = validate_payload(LoginSchema, request.get_json(silent=True))
    ident_value = (data.get("identifier") or data.get("username") or "").strip()
    resp, err = _authenticate_user_for_login(
        ident_value,
        data["password"],
        identifier_type=data.get("identifier_type"),
        portal=data.get("portal"),
    )
    if err is not None:
        return err
    return resp, 200


@auth_bp.post("/google")
@limiter.limit("20 per minute")
def google_login():
    data = validate_payload(GoogleAuthSchema, request.get_json(silent=True))
    if data.get("portal") == "manager":
        return error_response(
            "Manager accounts must sign in through the dedicated Manager Login page.",
            403,
            "MANAGER_PORTAL_REQUIRED",
        )

    try:
        user, newly_linked = authenticate_with_google(data["credential"])
    except GoogleAuthError as exc:
        db.session.rollback()
        return error_response(exc.message, exc.status_code, exc.code)

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = utc_now()
    access_token, refresh_token, csrf_token, _ = _issue_session_tokens(user)

    if newly_linked:
        record_audit_log(
            action="auth.google_linked",
            entity_type="user",
            entity_id=str(user.id),
            actor_user_id=user.id,
            actor_role=user.role,
        )
    record_audit_log(
        action="auth.google_login",
        entity_type="user",
        entity_id=str(user.id),
        actor_user_id=user.id,
        actor_role=user.role,
    )
    db.session.commit()

    resp = jsonify(
        {
            "success": True,
            "data": {
                "access_token": access_token,
                "csrf_token": csrf_token,
                "must_change_password": user.must_change_password,
                "user": _build_user_context(user),
            },
        }
    )
    set_refresh_cookies(resp, refresh_token)
    return resp, 200


@auth_bp.post("/google/link")
@auth_required()
@limiter.limit("10 per minute")
def link_google_account():
    data = validate_payload(GoogleAuthSchema, request.get_json(silent=True))
    try:
        user = link_google_account_for_user(g.current_user, data["credential"])
    except GoogleAuthError as exc:
        db.session.rollback()
        return error_response(exc.message, exc.status_code, exc.code)

    record_audit_log(
        action="auth.google_linked",
        entity_type="user",
        entity_id=str(user.id),
        actor_user_id=user.id,
        actor_role=user.role,
    )
    db.session.commit()
    return success_response(
        data={"user": _build_user_context(user)},
        message="Google account linked successfully.",
    )


@auth_bp.post("/manager/login")
@limiter.limit("15 per minute")
def manager_login():
    data = validate_payload(LoginSchema, request.get_json(silent=True))
    ident_value = (data.get("identifier") or data.get("username") or "").strip()
    resp, err = _authenticate_user_for_login(
        ident_value,
        data["password"],
        identifier_type=data.get("identifier_type"),
        portal="manager",
    )
    if err is not None:
        return err
    return resp, 200


@auth_bp.post("/manager/recovery-request")
@limiter.limit("5 per hour")
def manager_recovery_request():
    """
    Secure recovery endpoint for Manager Portal. Never leaks account existence or claims
    emails were sent when SMTP is unconfigured; logs recovery request and returns server CLI steps.
    """
    data = validate_payload(ManagerRecoveryRequestSchema, request.get_json(silent=True))
    ident = data["identifier"].strip().lower()
    manager = db.session.scalar(
        sa.select(User).where(
            User.role == "manager",
            sa.or_(
                sa.func.lower(User.username) == ident,
                sa.and_(User.email.isnot(None), sa.func.lower(User.email) == ident),
            ),
        )
    )
    if manager is not None:
        db.session.add(
            ManagerActivityLog(
                manager_user_id=manager.id,
                action="manager_recovery_requested",
                details={"identifier": ident},
                ip_address=_client_ip(),
            )
        )
        record_audit_log(
            action="auth.manager_recovery_requested",
            entity_type="user",
            entity_id=str(manager.id),
            actor_user_id=manager.id,
            actor_role="manager",
            reason="Manager password recovery initiated from login screen",
        )
        db.session.commit()

    return success_response(
        message=(
            "Automated email reset is not enabled on this server. To securely reset a Manager "
            "password, sign in to the backend host shell and run: "
            "flask --app wsgi:app reset-manager-password"
        ),
        data={"email_delivery_configured": False},
    )


@auth_bp.post("/refresh")
@jwt_required(refresh=True)
@limiter.limit("60 per minute")
def refresh():
    identity = get_jwt_identity()
    claims = get_jwt()
    refresh_jti = claims.get("jti")
    session_id = claims.get("session_id")

    try:
        user_uuid = uuid.UUID(str(identity))
        session_uuid = uuid.UUID(str(session_id))
    except (ValueError, TypeError):
        return error_response("Invalid refresh session.", 401, "INVALID_TOKEN")

    user = db.session.scalar(
        sa.select(User)
        .options(
            joinedload(User.customer_profile),
            joinedload(User.staff_profile),
            joinedload(User.creator),
        )
        .where(User.id == user_uuid)
    )
    active_session = db.session.get(UserSession, session_uuid)
    now = utc_now()

    if (
        user is None
        or not user.is_active
        or (
            user.role == "customer"
            and user.customer_profile
            and user.customer_profile.is_deleted
        )
        or active_session is None
        or active_session.user_id != user.id
        or active_session.revoked_at is not None
    ):
        return error_response(
            "Refresh session is invalid or expired.", 401, "SESSION_REVOKED"
        )

    expires_at = _as_utc(active_session.expires_at)
    if expires_at is not None and expires_at <= now:
        active_session.revoked_at = now
        db.session.commit()
        return error_response(
            "Refresh session has expired.", 401, "SESSION_EXPIRED"
        )

    grace_seconds = int(current_app.config.get("REFRESH_ROTATION_GRACE_SECONDS", 15))
    rotated_at = _as_utc(active_session.rotated_at)
    in_grace = (
        bool(active_session.previous_refresh_jti)
        and active_session.previous_refresh_jti == refresh_jti
        and rotated_at is not None
        and (now - rotated_at) <= timedelta(seconds=grace_seconds)
    )

    if active_session.refresh_jti != refresh_jti and not in_grace:
        active_session.revoked_at = now
        record_audit_log(
            action="auth.refresh_token_reuse_detected",
            entity_type="user_session",
            entity_id=str(active_session.id),
            actor_user_id=user.id,
            actor_role=user.role,
            reason="Presented superseded refresh token outside grace window",
        )
        db.session.commit()
        return error_response(
            "Refresh session is invalid or expired.", 401, "SESSION_REVOKED"
        )

    access_token, new_refresh_token, csrf_token, _ = _issue_session_tokens(
        user, existing_session=active_session
    )
    db.session.commit()

    resp = jsonify(
        {
            "success": True,
            "data": {
                "access_token": access_token,
                "csrf_token": csrf_token,
                "must_change_password": user.must_change_password,
                "user": _build_user_context(user),
            },
        }
    )
    set_refresh_cookies(resp, new_refresh_token)
    return resp, 200


@auth_bp.get("/admin-setup-status")
def admin_setup_status():
    has_admin = (
        db.session.scalar(sa.select(User.id).where(User.role == "admin").limit(1))
        is not None
    )
    return success_response(
        data={
            "has_admin": has_admin,
            "public_setup_available": False,
            "setup_token_configured": False,
            "requires_manager_portal": True,
        }
    )


@auth_bp.post("/admin-setup")
@limiter.limit("10 per hour")
def admin_setup():
    return error_response(
        "Public administrator registration is disabled. Only an authenticated Manager may create Administrator accounts in the Manager Portal.",
        403,
        "ADMIN_REGISTRATION_DISABLED",
    )


@auth_bp.post("/logout")
@jwt_required(optional=True, verify_type=False)
def logout():
    claims = get_jwt()
    session_id = claims.get("session_id") if claims else None
    if session_id:
        try:
            session_uuid = uuid.UUID(str(session_id))
            session = db.session.get(UserSession, session_uuid)
            if session is not None and session.revoked_at is None:
                session.revoked_at = utc_now()
                record_audit_log(
                    action="auth.logout",
                    entity_type="user_session",
                    entity_id=str(session.id),
                    actor_user_id=session.user_id,
                )
                db.session.commit()
        except ValueError:
            pass

    resp = jsonify({"success": True, "message": "Logged out successfully."})
    unset_jwt_cookies(resp)
    return resp, 200


@auth_bp.get("/me")
@auth_required(allow_password_change_pending=True)
def me():
    return success_response(data={"user": _build_user_context(g.current_user)})


@auth_bp.post("/change-password")
@auth_required(allow_password_change_pending=True)
def change_password():
    user: User = g.current_user
    data = validate_payload(ChangePasswordSchema, request.get_json(silent=True))

    if not verify_password(user.password_hash, data["current_password"]):
        return error_response(
            "Current password is incorrect.", 400, "INVALID_CURRENT_PASSWORD"
        )

    if data["current_password"] == data["new_password"]:
        return error_response(
            "New password must be different from your current password.",
            400,
            "SAME_PASSWORD",
        )

    is_valid, err_msg = validate_password_strength(data["new_password"])
    if not is_valid:
        return error_response(err_msg or "Weak password.", 422, "WEAK_PASSWORD")

    now = utc_now()
    user.password_hash = hash_password(data["new_password"])
    user.must_change_password = False
    user.password_changed_at = now

    # Revoke all previous sessions and issue a fresh active session
    sa_update = (
        sa.update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.session.execute(sa_update)

    access_token, refresh_token, csrf_token, _ = _issue_session_tokens(user)
    record_audit_log(
        action="auth.password_changed",
        entity_type="user",
        entity_id=str(user.id),
        actor_user_id=user.id,
        actor_role=user.role,
    )
    db.session.commit()

    resp = jsonify(
        {
            "success": True,
            "message": "Password updated successfully.",
            "data": {
                "access_token": access_token,
                "csrf_token": csrf_token,
                "must_change_password": False,
                "user": _build_user_context(user),
            },
        }
    )
    set_refresh_cookies(resp, refresh_token)
    return resp, 200
