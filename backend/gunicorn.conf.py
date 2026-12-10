import os
import subprocess
import sys
from pathlib import Path

# Single-worker gthread configuration tuned for Render Free (512 MB RAM)
bind = f"0.0.0.0:{os.environ.get('PORT', '5000')}"
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
worker_class = "gthread"
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "120"))
graceful_timeout = 30
keepalive = 5
max_requests = 1000
max_requests_jitter = 100
accesslog = "-"
errorlog = "-"


def _get_repo_alembic_heads(backend_dir: Path) -> set[str]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(backend_dir / "migrations" / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    return set(script.get_heads())


def _normalize_psycopg_dsn(raw_url: str) -> str:
    url = raw_url.strip()
    if url.startswith("postgresql+psycopg://"):
        return "postgresql://" + url[len("postgresql+psycopg://") :]
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


def ensure_migrations_if_needed() -> None:
    """
    Fast pre-start Alembic check to avoid booting a full second Python/Flask process on
    every Render Free wake-up when the PostgreSQL schema is already at head.
    """
    if os.environ.get("RUN_MIGRATIONS_ON_BOOT", "true").strip().lower() not in {
        "1",
        "true",
        "yes",
        "on",
    }:
        return

    raw_db_url = os.environ.get("DATABASE_URL", "").strip()
    if not raw_db_url or raw_db_url.startswith("sqlite"):
        return

    backend_dir = Path(__file__).resolve().parent
    try:
        heads = _get_repo_alembic_heads(backend_dir)
        if not heads:
            return

        import psycopg

        dsn = _normalize_psycopg_dsn(raw_db_url)
        with psycopg.connect(dsn, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT to_regclass('public.alembic_version') IS NOT NULL"
                )
                has_ver_table = bool(cur.fetchone()[0])
                current_revs: set[str] = set()
                if has_ver_table:
                    cur.execute("SELECT version_num FROM alembic_version")
                    current_revs = {row[0] for row in cur.fetchall() if row and row[0]}

        if current_revs == heads:
            print(
                f"[boot] Database schema already at Alembic head ({','.join(sorted(heads))}); skipping migration subprocess.",
                flush=True,
            )
            return
    except Exception as exc:
        print(
            f"[boot] Fast Alembic head check fell back to standard upgrade ({type(exc).__name__}).",
            flush=True,
        )

    print("[boot] Applying pending Alembic migrations...", flush=True)
    subprocess.run(
        [sys.executable, "-m", "flask", "--app", "wsgi:app", "db", "upgrade"],
        cwd=str(backend_dir),
        check=True,
    )


def on_starting(server):  # noqa: ARG001
    ensure_migrations_if_needed()
