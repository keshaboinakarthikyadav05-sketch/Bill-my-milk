# Backend & Supabase PostgreSQL Deployment Guide (Render)

## 1. Supabase PostgreSQL Setup
1. Create a Supabase project and retrieve the PostgreSQL **Session Pooler** URL from **Project Settings → Database → Connection string**. Use the pooler for the persistent Render backend and require SSL.
2. URL-encode special characters in the database password. Set the complete URL as `DATABASE_URL` in Render; never expose it to Vercel or browser code.
3. For a new empty database, apply `backend/migrations/` using `flask --app wsgi:app db upgrade`, or apply the current schema from `supabase/schema.sql` once. Alembic is the canonical ongoing migration system.
4. `backend/config.py` normalizes `postgres://` and `postgresql://` to `postgresql+psycopg://`. The application connects directly to PostgreSQL; Supabase Auth and PostgREST are not involved.

## 2. Invoice PDF Storage
By default in production (`STORAGE_BACKEND=postgres`), generated invoice PDFs are stored durably and privately in the PostgreSQL `stored_files` table (`BYTEA` with SHA-256 checksum and size validation). No Cloudflare R2 or AWS S3 account is required.

- **Do NOT use `STORAGE_BACKEND=local_private` in production on Render**: Render's ordinary container filesystem is ephemeral and is wiped on deploys or restarts.
- Optional S3-compatible storage: set `STORAGE_BACKEND=s3`, `STORAGE_ENDPOINT`, `STORAGE_REGION`, `STORAGE_BUCKET`, `STORAGE_ACCESS_KEY`, and `STORAGE_SECRET_KEY`.

## 3. Render Web Service Configuration
Create a **Web Service** linked to your GitHub repository (or deploy via `render.yaml`):
- **Root Directory**: `backend`
- **Runtime**: Python 3 (`backend/runtime.txt` specifies `python-3.12.8`)
- **Build Command**: `pip install -r requirements.txt`
- **Start Command**: `gunicorn -c gunicorn.conf.py wsgi:app`
- **Health Check Path**: `/api/v1/health`

The Blueprint marks `DATABASE_URL` as `sync: false` because it must be supplied from your Supabase project, and does not create an additional Render PostgreSQL database. `gunicorn.conf.py` binds `0.0.0.0:$PORT` with `workers=1`, `worker_class=gthread`, `threads=4`, and runs a fast pre-start Alembic head check so Render Free wake-ups avoid launching a duplicate migration Python process when the schema is already at head.

## 4. Required Production Environment Variables
Set these in Render → **Environment** (never commit them):
- `FLASK_ENV=production`
- `SECRET_KEY` (at least 32 random characters)
- `JWT_SECRET_KEY` (different, at least 32 random characters)
- `DATABASE_URL` (Supabase PostgreSQL Session Pooler URL with `sslmode=require`)
- `FRONTEND_URL` & `CORS_ORIGINS` (exact Vercel origin, e.g. `https://bill-my-milk-frontend.vercel.app`)
- `JWT_COOKIE_SECURE=true`
- `JWT_COOKIE_SAMESITE=None` (or `Lax` if Vercel and API share a root domain)
- `STORAGE_BACKEND=postgres`
- `TIMEZONE=Asia/Kolkata`
- `LOG_LEVEL=INFO`
- One-time Manager bootstrap variables (temporary): `MANAGER_INITIAL_NAME`, `MANAGER_INITIAL_USERNAME`, `MANAGER_INITIAL_EMAIL`, `MANAGER_INITIAL_PASSWORD=<initial_secret>`; delete `MANAGER_INITIAL_PASSWORD` once bootstrapped.
- Optional WhatsApp variables (when Meta Cloud API is enabled): `WHATSAPP_PROVIDER=meta_cloud`, `META_WHATSAPP_TOKEN`, `META_WHATSAPP_PHONE_NUMBER_ID`, `META_WHATSAPP_BUSINESS_ACCOUNT_ID`, `META_WHATSAPP_VERIFY_TOKEN`, `META_WHATSAPP_APP_SECRET`, `META_WHATSAPP_DEFAULT_TEMPLATE=bill_my_milk_monthly_invoice`, `META_WHATSAPP_TEMPLATE_LANG=en_US`, `META_WHATSAPP_USE_TEMPLATE=true`.

The checked-in Blueprint generates `SECRET_KEY` and `JWT_SECRET_KEY`. Update `FRONTEND_URL` and `CORS_ORIGINS` to match the actual deployed Vercel domain(s), without a trailing slash. Add preview domains only if the preview frontend should be authorized to make credentialed requests.

## 5. Initial Manager Bootstrap & Admin Provisioning (One-Time)
1. Deploy the service and confirm the startup logs show `flask --app wsgi:app db upgrade` succeeded.
2. Open the Render Shell once and run:
   ```bash
   python ../scripts/check_production_env.py
   flask --app wsgi:app bootstrap-manager --strict
   ```
3. Immediately delete `MANAGER_INITIAL_PASSWORD` from Render environment variables.
4. Log in at `/manager/login`, change the initial Manager password on `/change-password`, and provision Admin accounts from `/manager`.

## 6. Background Retry Worker (Optional Cron)
If using WhatsApp Cloud API, add a Render Cron Job (`*/15 * * * *`) in `backend/` running:
```bash
flask --app wsgi:app retry-whatsapp
```

## 7. Deployment & Rollback Verification
```bash
curl -sS https://<your-backend>.onrender.com/api/v1/health
```
Confirm HTTP `200`, `"database": "healthy"`, `"schema_ready": true`, `"environment": "production"`, and `"storage_backend": "postgres"` (or `"s3"`).

To roll back the latest schema migration only after assessing application compatibility and taking a backup, run inside `backend/`:
```bash
flask --app wsgi:app db downgrade -1
```
