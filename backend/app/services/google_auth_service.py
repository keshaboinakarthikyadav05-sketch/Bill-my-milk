from dataclasses import dataclass
from datetime import datetime, timezone as dt_tz
import sqlalchemy as sa
from flask import current_app
from sqlalchemy.orm import joinedload
from extensions import db
from app.models.user import User
from app.utils.timezone import utc_now
from app.utils.validators import is_valid_email, normalize_email

ALLOWED_GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    email_verified: bool


class GoogleAuthError(Exception):
    def __init__(self, message: str, status_code: int = 401, code: str = "GOOGLE_AUTH_FAILED"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def verify_google_id_token(credential: str) -> GoogleIdentity:
    """
    Cryptographically verify a Google Identity Services ID token using google-auth.
    Validates signature, issuer, audience (GOOGLE_CLIENT_ID), expiration, and email_verified.
    """
    client_id = (current_app.config.get("GOOGLE_CLIENT_ID") or "").strip()
    if not client_id:
        raise GoogleAuthError(
            "Google Sign-In is not configured on the server. Please contact your administrator.",
            status_code=503,
            code="GOOGLE_AUTH_NOT_CONFIGURED",
        )

    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    try:
        idinfo = id_token.verify_oauth2_token(
            credential,
            google_requests.Request(),
            audience=client_id,
        )
    except ValueError as exc:
        msg = str(exc).lower()
        if "expired" in msg or "token used too late" in msg:
            raise GoogleAuthError(
                "Your Google sign-in token has expired. Please click Continue with Google again.",
                status_code=401,
                code="GOOGLE_TOKEN_EXPIRED",
            ) from exc
        if "audience" in msg or "wrong recipient" in msg:
            raise GoogleAuthError(
                "Google authentication rejected: invalid application audience.",
                status_code=401,
                code="GOOGLE_INVALID_AUDIENCE",
            ) from exc
        raise GoogleAuthError(
            "Google token verification failed. Please try signing in again.",
            status_code=401,
            code="INVALID_GOOGLE_TOKEN",
        ) from exc
    except Exception as exc:
        raise GoogleAuthError(
            "Unable to verify Google Sign-In credentials right now. Please try again.",
            status_code=401,
            code="GOOGLE_VERIFICATION_FAILED",
        ) from exc

    issuer = str(idinfo.get("iss") or "").strip()
    if issuer not in ALLOWED_GOOGLE_ISSUERS:
        raise GoogleAuthError(
            "Google token issuer is not trusted.",
            status_code=401,
            code="GOOGLE_INVALID_ISSUER",
        )

    aud = str(idinfo.get("aud") or "").strip()
    if aud != client_id:
        raise GoogleAuthError(
            "Google authentication rejected: client ID mismatch.",
            status_code=401,
            code="GOOGLE_INVALID_AUDIENCE",
        )

    if idinfo.get("email_verified") is not True:
        raise GoogleAuthError(
            "Your Google email address is not verified. Verify your email with Google first.",
            status_code=403,
            code="GOOGLE_EMAIL_UNVERIFIED",
        )

    sub = str(idinfo.get("sub") or "").strip()
    email = normalize_email(idinfo.get("email"))
    if not sub or not is_valid_email(email):
        raise GoogleAuthError(
            "Google account did not return a valid verified email and subject.",
            status_code=401,
            code="INVALID_GOOGLE_TOKEN",
        )

    return GoogleIdentity(sub=sub, email=email, email_verified=True)


def _check_account_login_eligibility(user: User) -> None:
    if user.role == "manager":
        raise GoogleAuthError(
            "Manager accounts must sign in through the dedicated Manager Login page.",
            status_code=403,
            code="MANAGER_PORTAL_REQUIRED",
        )
    if user.role == "customer" and user.customer_profile and user.customer_profile.is_deleted:
        raise GoogleAuthError(
            "This customer account has been archived. Contact the administrator.",
            status_code=403,
            code="ACCOUNT_ARCHIVED",
        )
    if not user.is_active:
        raise GoogleAuthError(
            "This account has been deactivated. Contact your administrator or manager.",
            status_code=403,
            code="ACCOUNT_INACTIVE",
        )
    if user.locked_until is not None:
        locked_until = user.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=dt_tz.utc)
        if locked_until > utc_now():
            raise GoogleAuthError(
                "Account temporarily locked due to repeated failed login attempts. Please try again later.",
                status_code=423,
                code="ACCOUNT_LOCKED",
            )


def authenticate_with_google(credential: str) -> tuple[User, bool]:
    """
    Verify Google ID token and match/link strictly against an existing authorized
    Bill My Milk account (never creates users or trusts client-supplied roles).
    Returns (user, newly_linked).
    """
    identity = verify_google_id_token(credential)

    # 1. Existing linked Google identity check
    linked_users = list(
        db.session.scalars(
            sa.select(User)
            .options(
                joinedload(User.customer_profile),
                joinedload(User.staff_profile),
                joinedload(User.creator),
            )
            .where(User.google_sub == identity.sub)
        ).all()
    )
    if len(linked_users) > 1:
        raise GoogleAuthError(
            "Conflicting Google identity matches detected. Please contact your administrator.",
            status_code=409,
            code="GOOGLE_ACCOUNT_CONFLICT",
        )
    if len(linked_users) == 1:
        user = linked_users[0]
        if not user.email or not user.email.strip():
            raise GoogleAuthError(
                "Your account does not have a registered email address. Please contact the administrator to link your Google account.",
                status_code=403,
                code="EMAIL_NOT_REGISTERED",
            )
        if normalize_email(user.email) != identity.email:
            raise GoogleAuthError(
                "This Google account email conflicts with the registered email on your Bill My Milk account. Please contact your administrator.",
                status_code=403,
                code="GOOGLE_EMAIL_MISMATCH",
            )
        _check_account_login_eligibility(user)
        return user, False

    # 2. Safe first-time linking via verified registered email address
    email_matches = list(
        db.session.scalars(
            sa.select(User)
            .options(
                joinedload(User.customer_profile),
                joinedload(User.staff_profile),
                joinedload(User.creator),
            )
            .where(
                User.email.isnot(None),
                sa.func.lower(User.email) == identity.email,
            )
        ).all()
    )
    if not email_matches:
        raise GoogleAuthError(
            "No existing Bill My Milk account was found for this Google account. Please contact your administrator.",
            status_code=404,
            code="GOOGLE_ACCOUNT_NOT_FOUND",
        )
    if len(email_matches) > 1:
        raise GoogleAuthError(
            "Multiple accounts match this email address. Please contact your administrator.",
            status_code=409,
            code="AMBIGUOUS_ACCOUNT",
        )

    user = email_matches[0]
    if user.google_sub and user.google_sub != identity.sub:
        raise GoogleAuthError(
            "A different Google account is already linked to this Bill My Milk account. Please contact your administrator.",
            status_code=409,
            code="GOOGLE_ACCOUNT_CONFLICT",
        )

    _check_account_login_eligibility(user)
    user.google_sub = identity.sub
    user.google_linked_at = utc_now()
    return user, True


def link_google_account_for_user(user: User, credential: str) -> User:
    """Allow an already-authenticated non-manager user with a registered email to link Google."""
    if user.role == "manager":
        raise GoogleAuthError(
            "Manager accounts must sign in through the dedicated Manager Login page.",
            status_code=403,
            code="MANAGER_PORTAL_REQUIRED",
        )
    if not user.email or not user.email.strip():
        raise GoogleAuthError(
            "Your account does not have a registered email address. Please contact the administrator to link your Google account.",
            status_code=400,
            code="EMAIL_NOT_REGISTERED",
        )

    identity = verify_google_id_token(credential)
    if normalize_email(user.email) != identity.email:
        raise GoogleAuthError(
            "Signed-in Google email does not match the registered email address on your account.",
            status_code=403,
            code="GOOGLE_EMAIL_MISMATCH",
        )

    other = db.session.scalar(
        sa.select(User).where(User.google_sub == identity.sub, User.id != user.id)
    )
    if other is not None:
        raise GoogleAuthError(
            "This Google account is already linked to another Bill My Milk account.",
            status_code=409,
            code="GOOGLE_ACCOUNT_CONFLICT",
        )

    if user.google_sub and user.google_sub != identity.sub:
        raise GoogleAuthError(
            "A different Google account is already linked to your Bill My Milk account.",
            status_code=409,
            code="GOOGLE_ACCOUNT_CONFLICT",
        )

    user.google_sub = identity.sub
    user.google_linked_at = utc_now()
    return user
