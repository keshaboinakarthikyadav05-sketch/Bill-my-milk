import sqlalchemy as sa
from flask import Blueprint, current_app
from extensions import db
from app.utils.responses import error_response, success_response
from app.utils.timezone import business_now

health_bp = Blueprint("health", __name__, url_prefix="/api/v1")


@health_bp.get("/health")
def health_check():
    """Health check endpoint verifying application and database connectivity."""
    try:
        if db.engine.dialect.name == "postgresql":
            schema_ready = bool(
                db.session.scalar(
                    sa.text(
                        "SELECT to_regclass('public.users') IS NOT NULL "
                        "AND to_regclass('public.stored_files') IS NOT NULL"
                    )
                )
            )
        else:
            db.session.execute(sa.text("SELECT 1"))
            inspector = sa.inspect(db.engine)
            schema_ready = inspector.has_table("users") and inspector.has_table("stored_files")
        db_status = "healthy"
    except Exception:
        return error_response(
            "Database health check failed.",
            status_code=503,
            code="DATABASE_UNAVAILABLE",
        )

    whatsapp_provider = current_app.config.get("WHATSAPP_PROVIDER", "disabled")
    whatsapp_configured = (
        whatsapp_provider == "meta_cloud"
        and bool(current_app.config.get("META_WHATSAPP_TOKEN"))
        and bool(current_app.config.get("META_WHATSAPP_PHONE_NUMBER_ID"))
    )

    return success_response(
        data={
            "status": "ok",
            "database": db_status,
            "schema_ready": schema_ready,
            "environment": current_app.config.get("ENV_NAME", "unknown"),
            "timezone": current_app.config.get("TIMEZONE", "Asia/Kolkata"),
            "server_time_ist": business_now().isoformat(),
            "storage_backend": current_app.config.get("STORAGE_BACKEND", "local_private"),
            "whatsapp_provider": whatsapp_provider,
            "whatsapp_configured": whatsapp_configured,
        }
    )
