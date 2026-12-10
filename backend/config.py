import os
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent

# Load .env from repo root or backend directory for local development only.
# Existing environment variables always take precedence.
if os.environ.get("FLASK_ENV", "development").lower() not in {"production", "testing"}:
    for env_path in (REPO_ROOT / ".env", BASE_DIR / ".env"):
        if env_path.exists():
            load_dotenv(env_path, override=False)


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _normalize_database_url(raw_url: str | None) -> str | None:
    if not raw_url:
        return None
    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://") and "+psycopg" not in url.split("://", 1)[0]:
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def _parse_csv(raw: str | None, default: list[str]) -> list[str]:
    if not raw:
        return default
    items = [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]
    return items or default


APPROVED_PRODUCTION_ORIGINS = [
    "https://bill-my-milk-frontend.vercel.app",
]


def _build_cors_origins(*, include_production_defaults: bool = False) -> list[str]:
    default_origins = (
        list(APPROVED_PRODUCTION_ORIGINS)
        if include_production_defaults
        else ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    raw_cors = os.environ.get("CORS_ORIGINS")
    origins = _parse_csv(raw_cors, default_origins) if raw_cors else list(default_origins)

    default_frontend = (
        APPROVED_PRODUCTION_ORIGINS[0]
        if include_production_defaults
        else "http://localhost:5173"
    )
    frontend_url = (os.environ.get("FRONTEND_URL") or default_frontend).strip().rstrip("/")
    if frontend_url and frontend_url not in origins:
        origins.append(frontend_url)

    if include_production_defaults:
        for required_origin in APPROVED_PRODUCTION_ORIGINS:
            if required_origin not in origins:
                origins.append(required_origin)

    return origins


class BaseConfig:
    APP_NAME = "Bill My Milk – Smart Milk Billing & Delivery Management"
    API_VERSION = "v1"
    TIMEZONE = os.environ.get("TIMEZONE", "Asia/Kolkata")
    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()
    SLOW_REQUEST_THRESHOLD_MS = int(os.environ.get("SLOW_REQUEST_THRESHOLD_MS", "2000"))
    ENABLE_PERF_LOGGING = _as_bool(os.environ.get("ENABLE_PERF_LOGGING"), default=True)

    SECRET_KEY = os.environ.get("SECRET_KEY", "")
    JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY", "")

    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 300,
        "pool_size": int(os.environ.get("DB_POOL_SIZE", "5")),
        "max_overflow": int(os.environ.get("DB_MAX_OVERFLOW", "5")),
        "pool_timeout": int(os.environ.get("DB_POOL_TIMEOUT", "20")),
        "connect_args": {
            "connect_timeout": int(os.environ.get("DB_CONNECT_TIMEOUT", "10")),
            "application_name": "billmymilk",
        },
    }

    # JWT configuration: access token via Bearer header, refresh token via HttpOnly cookie
    JWT_TOKEN_LOCATION = ["headers", "cookies"]
    JWT_HEADER_NAME = "Authorization"
    JWT_HEADER_TYPE = "Bearer"
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        minutes=int(os.environ.get("JWT_ACCESS_TOKEN_EXPIRES_MINUTES", "15"))
    )
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(
        days=int(os.environ.get("JWT_REFRESH_TOKEN_EXPIRES_DAYS", "7"))
    )
    JWT_REFRESH_COOKIE_NAME = "billmymilk_refresh_token"
    JWT_REFRESH_COOKIE_PATH = "/api/v1/auth"
    JWT_REFRESH_CSRF_COOKIE_NAME = "billmymilk_csrf_refresh"
    JWT_REFRESH_CSRF_COOKIE_PATH = "/api/v1/auth"
    JWT_CSRF_CHECK_FORM = False
    JWT_COOKIE_CSRF_PROTECT = True
    JWT_COOKIE_HTTPONLY = True
    JWT_COOKIE_SECURE = _as_bool(os.environ.get("JWT_COOKIE_SECURE"), default=False)
    JWT_COOKIE_SAMESITE = os.environ.get("JWT_COOKIE_SAMESITE", "Lax")
    REFRESH_ROTATION_GRACE_SECONDS = int(
        os.environ.get("REFRESH_ROTATION_GRACE_SECONDS", "15")
    )
    JWT_ERROR_MESSAGE_KEY = "error"

    # CORS
    FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://localhost:5173").strip().rstrip("/")
    CORS_ORIGINS = _build_cors_origins(
        include_production_defaults=os.environ.get("FLASK_ENV", "development").lower()
        == "production"
    )

    # Rate Limiting & Account Lockout
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True
    LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", "5"))
    LOGIN_LOCKOUT_MINUTES = int(os.environ.get("LOGIN_LOCKOUT_MINUTES", "15"))

    # Private Invoice Storage ("postgres" recommended free prod, "s3" optional, "local_private" dev only)
    STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "local_private").lower()
    MAX_DB_FILE_SIZE_BYTES = int(
        os.environ.get("MAX_DB_FILE_SIZE_BYTES", str(5 * 1024 * 1024))
    )
    LOCAL_PRIVATE_STORAGE_DIR = os.environ.get(
        "LOCAL_PRIVATE_STORAGE_DIR",
        str(BASE_DIR / "private_storage"),
    )
    STORAGE_ENDPOINT = os.environ.get("STORAGE_ENDPOINT", "")
    STORAGE_REGION = os.environ.get("STORAGE_REGION", "auto")
    STORAGE_BUCKET = os.environ.get("STORAGE_BUCKET", "")
    STORAGE_ACCESS_KEY = os.environ.get("STORAGE_ACCESS_KEY", "")
    STORAGE_SECRET_KEY = os.environ.get("STORAGE_SECRET_KEY", "")
    SIGNED_URL_EXPIRY_SECONDS = int(os.environ.get("SIGNED_URL_EXPIRY_SECONDS", "300"))

    # Official Meta WhatsApp Business Cloud API
    WHATSAPP_PROVIDER = os.environ.get("WHATSAPP_PROVIDER", "disabled").lower()
    META_WHATSAPP_TOKEN = os.environ.get("META_WHATSAPP_TOKEN", "")
    META_WHATSAPP_PHONE_NUMBER_ID = os.environ.get("META_WHATSAPP_PHONE_NUMBER_ID", "")
    META_WHATSAPP_BUSINESS_ACCOUNT_ID = os.environ.get(
        "META_WHATSAPP_BUSINESS_ACCOUNT_ID", ""
    )
    META_WHATSAPP_VERIFY_TOKEN = os.environ.get("META_WHATSAPP_VERIFY_TOKEN", "")
    META_WHATSAPP_APP_SECRET = os.environ.get("META_WHATSAPP_APP_SECRET", "")
    META_WHATSAPP_API_VERSION = os.environ.get("META_WHATSAPP_API_VERSION", "v21.0")
    META_WHATSAPP_DEFAULT_TEMPLATE = os.environ.get(
        "META_WHATSAPP_DEFAULT_TEMPLATE", "bill_my_milk_monthly_invoice"
    )
    META_WHATSAPP_TEMPLATE_LANG = os.environ.get("META_WHATSAPP_TEMPLATE_LANG", "en_US")
    META_WHATSAPP_USE_TEMPLATE = _as_bool(
        os.environ.get("META_WHATSAPP_USE_TEMPLATE"), default=True
    )
    WHATSAPP_MAX_RETRIES = int(os.environ.get("WHATSAPP_MAX_RETRIES", "3"))

    # Initial Manager & Admin bootstrap variables (never persisted as secrets in code)
    MANAGER_INITIAL_NAME = os.environ.get("MANAGER_INITIAL_NAME", "Bill My Milk Manager")
    MANAGER_INITIAL_USERNAME = os.environ.get("MANAGER_INITIAL_USERNAME", "Dairy@gmail.com")
    MANAGER_INITIAL_EMAIL = os.environ.get("MANAGER_INITIAL_EMAIL", "Dairy@gmail.com")
    MANAGER_INITIAL_PASSWORD = os.environ.get("MANAGER_INITIAL_PASSWORD", "")

    ADMIN_INITIAL_NAME = os.environ.get("ADMIN_INITIAL_NAME", "Karthik")
    ADMIN_INITIAL_USERNAME = os.environ.get("ADMIN_INITIAL_USERNAME", "Karthik")
    ADMIN_INITIAL_PASSWORD = os.environ.get("ADMIN_INITIAL_PASSWORD", "")
    ADMIN_SETUP_TOKEN = os.environ.get("ADMIN_SETUP_TOKEN", "")
    GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()

    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB request cap


class DevelopmentConfig(BaseConfig):
    DEBUG = False
    TESTING = False
    ENV_NAME = "development"
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-insecure-secret-change-in-prod"
    JWT_SECRET_KEY = (
        os.environ.get("JWT_SECRET_KEY") or "dev-only-insecure-jwt-secret-change-in-prod"
    )
    SQLALCHEMY_DATABASE_URI = _normalize_database_url(os.environ.get("DATABASE_URL")) or (
        "postgresql+psycopg://postgres:postgres@localhost:5432/dairyflow"
    )


class TestingConfig(BaseConfig):
    DEBUG = False
    TESTING = True
    ENV_NAME = "testing"
    SECRET_KEY = os.environ.get("TEST_SECRET_KEY") or "test-secret-key-at-least-32-bytes-long"
    JWT_SECRET_KEY = (
        os.environ.get("TEST_JWT_SECRET_KEY") or "test-jwt-secret-key-at-least-32-bytes"
    )
    SQLALCHEMY_DATABASE_URI = _normalize_database_url(
        os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    ) or "postgresql+psycopg://postgres:postgres@localhost:5432/dairyflow_test"
    JWT_COOKIE_SECURE = False
    JWT_COOKIE_CSRF_PROTECT = True
    RATELIMIT_ENABLED = True
    RATELIMIT_STORAGE_URI = "memory://"
    WHATSAPP_PROVIDER = os.environ.get("TEST_WHATSAPP_PROVIDER", "mock")
    STORAGE_BACKEND = "local_private"


class ProductionConfig(BaseConfig):
    DEBUG = False
    TESTING = False
    ENV_NAME = "production"
    SECRET_KEY = ""
    JWT_SECRET_KEY = ""
    JWT_COOKIE_SECURE = True
    # Vercel frontend -> Render backend requires SameSite=None over HTTPS for cross-site refresh cookies
    JWT_COOKIE_SAMESITE = os.environ.get("JWT_COOKIE_SAMESITE", "None")
    WHATSAPP_PROVIDER = os.environ.get("WHATSAPP_PROVIDER", "disabled").lower()
    STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "postgres").lower()
    MANAGER_INITIAL_USERNAME = os.environ.get("MANAGER_INITIAL_USERNAME", "")
    MANAGER_INITIAL_EMAIL = os.environ.get("MANAGER_INITIAL_EMAIL", "")
    ADMIN_INITIAL_PASSWORD = ""
    ADMIN_SETUP_TOKEN = ""

    @classmethod
    def validate(cls) -> dict:
        database_url = _normalize_database_url(os.environ.get("DATABASE_URL"))
        if not database_url:
            raise RuntimeError("DATABASE_URL environment variable is required in production.")
        if database_url.startswith("sqlite"):
            raise RuntimeError("SQLite is prohibited in production. Configure PostgreSQL DATABASE_URL.")

        secret_key = os.environ.get("SECRET_KEY", "")
        jwt_secret = os.environ.get("JWT_SECRET_KEY", "")
        if len(secret_key) < 32 or "replace-with" in secret_key or "dev-only" in secret_key:
            raise RuntimeError(
                "SECRET_KEY must be set to a strong non-placeholder random value (>= 32 chars) in production."
            )
        if len(jwt_secret) < 32 or "replace-with" in jwt_secret or "dev-only" in jwt_secret:
            raise RuntimeError(
                "JWT_SECRET_KEY must be set to a strong non-placeholder random value (>= 32 chars) in production."
            )

        whatsapp_provider = os.environ.get("WHATSAPP_PROVIDER", "disabled").strip().lower()
        if whatsapp_provider == "mock":
            raise RuntimeError("WHATSAPP_PROVIDER='mock' is prohibited in production.")

        samesite_raw = (os.environ.get("JWT_COOKIE_SAMESITE") or cls.JWT_COOKIE_SAMESITE).strip()
        samesite_map = {"none": "None", "lax": "Lax", "strict": "Strict"}
        samesite = samesite_map.get(samesite_raw.lower())
        if not samesite:
            raise RuntimeError("JWT_COOKIE_SAMESITE must be one of None, Lax, or Strict.")

        storage_backend = (os.environ.get("STORAGE_BACKEND") or "postgres").strip().lower()
        if storage_backend == "local_private":
            raise RuntimeError(
                "STORAGE_BACKEND='local_private' uses local disk, which is ephemeral on Render. Use STORAGE_BACKEND='postgres' (or 's3') in production."
            )
        if storage_backend not in {"postgres", "s3"}:
            raise RuntimeError(
                "Production STORAGE_BACKEND must be 'postgres' (PostgreSQL durable storage) or 's3'."
            )
        if storage_backend == "s3":
            for key in ("STORAGE_BUCKET", "STORAGE_ACCESS_KEY", "STORAGE_SECRET_KEY"):
                if not os.environ.get(key):
                    raise RuntimeError(f"{key} is required when STORAGE_BACKEND=s3 in production.")

        return {
            "SQLALCHEMY_DATABASE_URI": database_url,
            "SECRET_KEY": secret_key,
            "JWT_SECRET_KEY": jwt_secret,
            "CORS_ORIGINS": _build_cors_origins(include_production_defaults=True),
            "FRONTEND_URL": (
                os.environ.get("FRONTEND_URL") or APPROVED_PRODUCTION_ORIGINS[0]
            )
            .strip()
            .rstrip("/"),
            "STORAGE_BACKEND": storage_backend,
            "WHATSAPP_PROVIDER": whatsapp_provider,
            "JWT_COOKIE_SAMESITE": samesite,
            "JWT_COOKIE_SECURE": True,
        }


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
