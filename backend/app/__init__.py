from datetime import timedelta, timezone as dt_tz
import logging
import time
import uuid
import click
import sqlalchemy as sa
from flask import Flask, g, request
from flask_jwt_extended.exceptions import JWTExtendedException
from flask_limiter.errors import RateLimitExceeded
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from config import CONFIG_MAP, ProductionConfig
from extensions import cors, db, jwt, limiter, migrate
from app.jobs.retry_whatsapp import process_due_whatsapp_retries
from app.models.user import User, UserSession
from app.routes import register_blueprints
from app.services.bootstrap_service import (
    bootstrap_initial_admin,
    bootstrap_initial_manager,
    reset_manager_password_from_cli,
)
from app.utils.responses import error_response
from app.utils.timezone import utc_now


def create_app(config_name: str | None = None) -> Flask:
    flask_app = Flask(__name__)

    env_name = (config_name or "development").lower()
    if env_name not in CONFIG_MAP:
        env_name = "development"

    cfg_class = CONFIG_MAP[env_name]
    flask_app.config.from_object(cfg_class)
    if env_name == "production":
        flask_app.config.update(ProductionConfig.validate())
        flask_app.wsgi_app = ProxyFix(
            flask_app.wsgi_app, x_for=1, x_proto=1, x_host=1
        )

    logging.basicConfig(
        level=getattr(logging, flask_app.config.get("LOG_LEVEL", "INFO"), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    # Initialize extensions
    db.init_app(flask_app)
    migrate.init_app(flask_app, db)
    jwt.init_app(flask_app)
    limiter.init_app(flask_app)
    cors.init_app(
        flask_app,
        resources={
            r"/api/*": {
                "origins": flask_app.config.get("CORS_ORIGINS", []),
                "supports_credentials": True,
                "allow_headers": ["Content-Type", "Authorization", "X-CSRF-TOKEN"],
                "methods": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                "expose_headers": ["Content-Disposition", "X-Response-Time-Ms"],
            }
        },
    )

    # Ensure all models are imported so Alembic/Flask-Migrate registers every table
    from app import models as _models  # noqa: F401

    _register_jwt_handlers()
    _register_error_handlers(flask_app)
    _register_performance_monitoring(flask_app)
    _register_security_headers(flask_app)
    register_blueprints(flask_app)
    _register_cli_commands(flask_app)

    return flask_app


def _as_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=dt_tz.utc)
    return dt


def _register_jwt_handlers():
    @jwt.token_in_blocklist_loader
    def check_if_token_revoked(jwt_header, jwt_payload):
        jti = jwt_payload.get("jti")
        token_type = jwt_payload.get("type")
        identity = jwt_payload.get("sub")
        session_id = jwt_payload.get("session_id")

        try:
            user_uuid = uuid.UUID(str(identity))
        except (ValueError, TypeError):
            return True

        user = db.session.scalar(
            sa.select(User)
            .options(
                joinedload(User.customer_profile),
                joinedload(User.staff_profile),
                joinedload(User.creator),
            )
            .where(User.id == user_uuid)
        )
        if user is None or not user.is_active:
            return True
        if user.role == "customer" and user.customer_profile and user.customer_profile.is_deleted:
            return True
        g._jwt_user = user

        if session_id:
            try:
                session_uuid = uuid.UUID(str(session_id))
            except ValueError:
                return True
            session = db.session.get(UserSession, session_uuid)
            if session is None or session.revoked_at is not None:
                return True
            g._jwt_session = session

            now = utc_now()
            expires_at = _as_utc(session.expires_at)
            if expires_at is not None and expires_at <= now:
                return True

            grace_seconds = int(15)
            try:
                from flask import current_app
                grace_seconds = int(
                    current_app.config.get("REFRESH_ROTATION_GRACE_SECONDS", 15)
                )
            except RuntimeError:
                pass
            rotated_at = _as_utc(session.rotated_at)
            in_grace_window = (
                rotated_at is not None
                and (now - rotated_at) <= timedelta(seconds=grace_seconds)
            )

            if token_type == "refresh":
                if session.refresh_jti == jti:
                    return False
                if (
                    session.previous_refresh_jti
                    and session.previous_refresh_jti == jti
                    and in_grace_window
                ):
                    return False
                # Detect potential stolen refresh token replay outside rotation grace window
                session.revoked_at = now
                db.session.commit()
                return True

            if token_type == "access":
                if not session.access_jti or session.access_jti == jti:
                    return False
                if (
                    session.previous_access_jti
                    and session.previous_access_jti == jti
                    and rotated_at is not None
                    and (now - rotated_at) <= timedelta(seconds=max(grace_seconds * 2, 30))
                ):
                    return False
                return True

        return False

    @jwt.expired_token_loader
    def expired_token_callback(jwt_header, jwt_payload):
        return error_response("Authentication token has expired.", 401, "TOKEN_EXPIRED")

    @jwt.invalid_token_loader
    def invalid_token_callback(reason):
        return error_response("Invalid authentication token.", 401, "INVALID_TOKEN")

    @jwt.unauthorized_loader
    def missing_token_callback(reason):
        return error_response("Authentication required.", 401, "UNAUTHORIZED")

    @jwt.revoked_token_loader
    def revoked_token_callback(jwt_header, jwt_payload):
        return error_response(
            "Session has been revoked. Please log in again.", 401, "SESSION_REVOKED"
        )


def _register_error_handlers(flask_app: Flask):
    @flask_app.errorhandler(ValidationError)
    def handle_validation_error(err: ValidationError):
        return error_response(
            "Validation failed.", 422, "VALIDATION_ERROR", details=err.messages
        )

    @flask_app.errorhandler(RateLimitExceeded)
    def handle_rate_limit(err: RateLimitExceeded):
        return error_response(
            "Too many requests. Please wait before trying again.",
            429,
            "RATE_LIMIT_EXCEEDED",
        )

    @flask_app.errorhandler(IntegrityError)
    def handle_integrity_error(err: IntegrityError):
        db.session.rollback()
        flask_app.logger.warning("Database integrity error on %s", request.path)
        return error_response(
            "The operation conflicts with an existing record or database constraint.",
            409,
            "CONFLICT",
        )

    @flask_app.errorhandler(HTTPException)
    def handle_http_exception(err: HTTPException):
        return error_response(
            err.description or "Request error.",
            err.code or 400,
            (err.name or "HTTP_ERROR").upper().replace(" ", "_"),
        )

    @flask_app.errorhandler(JWTExtendedException)
    def handle_jwt_exception(err: JWTExtendedException):
        return error_response(
            str(err) or "Authentication error.",
            401,
            "JWT_ERROR",
        )

    @flask_app.errorhandler(Exception)
    def handle_unexpected_error(err: Exception):
        db.session.rollback()
        flask_app.logger.exception("Unhandled error on %s", request.path)
        return error_response(
            "An unexpected internal error occurred.", 500, "INTERNAL_SERVER_ERROR"
        )


def _register_performance_monitoring(flask_app: Flask):
    perf_logger = logging.getLogger("billmymilk.perf")

    @flask_app.before_request
    def _perf_before_request():
        g._perf_start = time.perf_counter()
        g._perf_timestamp = utc_now().isoformat()

    @flask_app.after_request
    def _perf_after_request(response):
        start = getattr(g, "_perf_start", None)
        if start is None:
            return response

        duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
        response.headers.setdefault("X-Response-Time-Ms", f"{duration_ms:.2f}")

        if not flask_app.config.get("ENABLE_PERF_LOGGING", True) or request.method == "OPTIONS":
            return response

        threshold_ms = float(flask_app.config.get("SLOW_REQUEST_THRESHOLD_MS", 2000))
        ts = getattr(g, "_perf_timestamp", utc_now().isoformat())
        endpoint_name = request.endpoint or "-"
        # Log strictly safe operational fields (no query strings, cookies, tokens, or payloads)
        msg = (
            "method=%s endpoint=%s path=%s status=%s duration_ms=%.2f timestamp=%s"
        )
        if duration_ms >= threshold_ms:
            perf_logger.warning(
                "SLOW_REQUEST " + msg,
                request.method,
                endpoint_name,
                request.path,
                response.status_code,
                duration_ms,
                ts,
            )
        else:
            perf_logger.info(
                "REQUEST " + msg,
                request.method,
                endpoint_name,
                request.path,
                response.status_code,
                duration_ms,
                ts,
            )
        return response


def _register_security_headers(flask_app: Flask):
    @flask_app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        response.headers.setdefault("Cache-Control", "no-store")
        if request.path.startswith("/api/v1/docs"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self' https://unpkg.com; "
                "style-src 'self' 'unsafe-inline' https://unpkg.com; "
                "script-src 'self' 'unsafe-inline' https://unpkg.com; "
                "img-src 'self' data:;"
            )
        else:
            response.headers.setdefault(
                "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
            )
        return response


def _register_cli_commands(flask_app: Flask):
    @flask_app.cli.command("bootstrap-admin")
    @click.option("--strict", is_flag=True, help="Fail if bootstrap env vars are missing.")
    def bootstrap_admin_cmd(strict: bool):
        """Create initial administrator from environment variables if no admin exists."""
        result = bootstrap_initial_admin(strict=strict)
        click.echo(f"Bootstrap result: {result}")

    @flask_app.cli.command("bootstrap-manager")
    @click.option("--strict", is_flag=True, help="Fail if manager bootstrap env vars are missing.")
    def bootstrap_manager_cmd(strict: bool):
        """Create initial manager from environment variables if no manager exists."""
        result = bootstrap_initial_manager(strict=strict)
        click.echo(f"Manager bootstrap result: {result}")

    @flask_app.cli.command("reset-manager-password")
    @click.option("--username", default="Dairy@gmail.com", help="Manager username or email.")
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    def reset_manager_password_cmd(username: str, password: str):
        """Secure CLI workflow to reset a Manager account password."""
        result = reset_manager_password_from_cli(username, password)
        click.echo(f"Manager recovery result: {result}")

    @flask_app.cli.command("retry-whatsapp")
    def retry_whatsapp_cmd():
        """Process scheduled WhatsApp retries for failed deliveries."""
        result = process_due_whatsapp_retries()
        click.echo(f"WhatsApp retry result: {result}")
