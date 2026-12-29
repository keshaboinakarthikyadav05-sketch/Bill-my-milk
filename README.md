# Bill My Milk – Smart Milk Billing & Delivery Management

[![Live Demo](https://img.shields.io/badge/Live_Demo-Vercel-000000?style=flat-square&logo=vercel&logoColor=white)](https://bill-my-milk-frontend.vercel.app)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/Flask-3.1-000000?style=flat-square&logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-SQLAlchemy_2.0-4169E1?style=flat-square&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![React](https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-Vite-3178C6?style=flat-square&logo=typescript&logoColor=white)](https://www.typescriptlang.org/)

**Smart Milk Billing & Delivery Management**

Bill My Milk is a production-ready multi-role dairy subscription, daily milk delivery, monthly billing, PDF/Excel reporting, and WhatsApp Business Cloud API invoicing platform built with **React + TypeScript + Vite + Tailwind CSS** and **Python + Flask + SQLAlchemy + PostgreSQL**.

---

## Key Features

- **Four Role-Isolated Portals**:
  - **Manager (`/manager/login` & `/manager`)**: Strictly restricted administration governance portal used only to create, view, activate/deactivate, and reset Administrator accounts with Manager activity audit logs (no access to dairy operational or customer billing endpoints).
  - **Admin**: Live PostgreSQL operational dashboard, customer management, effective-dated milk price schedules, delivery staff management & customer assignments, delivery correction & audit history, Decimal monthly billing (draft/finalize/adjust/revise), payment allocation & voiding, 9 Excel exports, PDF invoices, and official Meta WhatsApp Business Cloud API dispatch.
  - **Staff**: Mobile-first quick delivery entry (`500 ml` – `4 L`, custom millilitres, and `Not Taken`), bulk transactional saves, assigned-customer-only isolation, and daily completion tracking.
  - **Customer**: Daily morning/evening consumption viewer, monthly summaries, payment & balance history, secure PDF invoice downloads, and delivery correction requests.
- **Security**: Argon2id password hashing, one-time initial Manager bootstrap via environment variables (`bootstrap-manager`), forced password change on first login, public admin self-registration disabled (`403`), login rate limiting + account lockout, HttpOnly refresh cookie rotation with CSRF verification and DB-backed session revocation, strict backend RBAC, and private invoice object storage.

---

## Technology Stack

- **Frontend**: React 19, TypeScript, Vite, React Router, Tailwind CSS, Axios, React Hook Form, Zod, Recharts, Lucide Icons, Vitest.
- **Backend**: Python 3.11+ (tested on 3.14), Flask 3.1 (Application Factory), SQLAlchemy 2.0, Flask-Migrate (Alembic), PostgreSQL (`psycopg` v3), Flask-JWT-Extended, Flask-Limiter, Argon2-cffi, Marshmallow, ReportLab, OpenPyXL, Boto3, Gunicorn, Pytest.
- **Infrastructure**: Vercel (Frontend), Render (Backend Web Service), Supabase PostgreSQL (Database), optional S3-compatible private object storage (Cloudflare R2 / AWS S3), Official Meta WhatsApp Business Cloud API.

---

## Project Structure

```text
Dairy_Farm/
  frontend/
    src/
      components/        # DataTable, Modal, ConfirmDialog, StatusBadge, EmptyState
      context/           # AuthContext, ToastContext
      layouts/           # Role-aware DashboardLayout (desktop + mobile staff nav)
      pages/
        auth/            # LoginPage, ManagerLoginPage, ChangePasswordPage
        manager/         # ManagerDashboardPage (Admin account provisioning only)
        admin/           # AdminDashboard, Customers, Staff, Deliveries, Billing, Payments, Reports, WhatsApp, Settings
        staff/           # StaffDashboard, StaffQuickEntry, StaffCustomers, StaffHistory
        customer/        # CustomerDashboard, CustomerConsumption, CustomerBills, CustomerPayments
      routes/            # ProtectedRoute
      services/          # Axios client + in-memory Bearer + refresh/CSRF handling
      types/             # TypeScript domain models
      utils/             # INR formatting, IST date utilities
      test/              # Vitest + React Testing Library tests
    vercel.json
    package.json
  backend/
    app/
      models/            # Normalized PostgreSQL tables, constraints, partial unique indexes
      schemas/           # Marshmallow request validators
      routes/            # Versioned /api/v1 REST blueprints + OpenAPI/Swagger
      services/          # Business logic (auth, billing, payments, PDF, Excel, WhatsApp, bootstrap)
      permissions/       # RBAC & tenant/assignment isolation decorators
      utils/             # Money (Decimal), passwords (Argon2id), timezone (Asia/Kolkata), validators
      jobs/              # Retry worker for failed WhatsApp deliveries
      storage/           # Private S3-compatible and dev local-private invoice storage
    migrations/          # Alembic database migrations
    tests/               # Pytest automated test suite
    config.py
    extensions.py
    wsgi.py
    requirements.txt
  docs/                  # Architecture, Schema + ER diagram, API, Security, Deployment & Operations guides
  scripts/               # PostgreSQL backup, restore, and production env verification scripts
  supabase/              # Supabase SQL schema export and database migration guide
  .env.example
  .gitignore
  render.yaml
```

---

## Local Installation & Setup

### Prerequisites
- Python 3.11+ (3.12 recommended for Render; verified on Python 3.14.6)
- Node.js 20+ (verified on Node 24.18)
- PostgreSQL 15+ (verified on PostgreSQL 18.7)

### 1. Configure Environment
Copy `.env.example` to `.env` and fill in your local PostgreSQL credentials and secrets:
```powershell
Copy-Item .env.example .env
```
Ensure `DATABASE_URL` points to an existing local PostgreSQL database. For production, use the Supabase Session Pooler URL (with SSL) in Render; never put it in Vercel or a `VITE_*` variable. Set `MANAGER_INITIAL_USERNAME`, `MANAGER_INITIAL_EMAIL`, and `MANAGER_INITIAL_PASSWORD` in your environment before bootstrapping.

### 2. Backend Setup
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
$env:FLASK_ENV="development"
.\.venv\Scripts\flask.exe --app wsgi:app db upgrade
.\.venv\Scripts\flask.exe --app wsgi:app bootstrap-manager --strict
```

Run backend development server:
```powershell
$env:FLASK_ENV="development"
.\.venv\Scripts\python.exe wsgi.py
```
API docs (Swagger UI): `http://localhost:5000/api/v1/docs`  
Health check: `http://localhost:5000/api/v1/health`

### 3. Frontend Setup
```powershell
cd frontend
npm install
npm run dev
```
Frontend runs at `http://localhost:5173` (proxying `/api` to `http://127.0.0.1:5000`).

---

## Supabase, Vercel & Render Deployment

The backend connects directly to PostgreSQL using SQLAlchemy/psycopg. Supabase Auth and the Supabase JavaScript client are not used; the existing Flask authentication, authorization, APIs, and database models remain in place.

### Supabase setup and schema
1. Create a Supabase project and copy its **Session pooler** connection string from **Project Settings → Database → Connection string**. Use SSL and URL-encode any special characters in the password.
2. Keep the Supabase database empty for a new installation. Apply the checked-in Alembic migrations from `backend/`:
   ```powershell
   $env:DATABASE_URL="postgresql+psycopg://<user>:<password>@<session-pooler-host>:5432/postgres?sslmode=require"
   .\.venv\Scripts\flask.exe --app wsgi:app db upgrade
   ```
   Or use `supabase/schema.sql` to create the current schema in the Supabase SQL Editor. Alembic migrations remain canonical for future schema changes; do not apply both setup methods to the same empty database.
3. Configure `DATABASE_URL` with the same connection string in Render. For local development, use a local PostgreSQL URL or a dedicated non-production Supabase database.

### Existing PostgreSQL data migration
Before cutover, stop writes to the existing system and make a custom-format backup. Restore it to a new, empty Supabase database with PostgreSQL client tools:
```powershell
$env:SOURCE_DATABASE_URL="postgresql://<user>:<password>@<old-host>:5432/<database>?sslmode=require"
pg_dump $env:SOURCE_DATABASE_URL --format=custom --no-owner --no-privileges --file=.\dairyflow-backup.dump
$env:SUPABASE_DATABASE_URL="postgresql://<user>:<password>@<session-pooler-host>:5432/postgres?sslmode=require"
pg_restore --dbname=$env:SUPABASE_DATABASE_URL --no-owner --no-privileges --exit-on-error .\dairyflow-backup.dump
```
Use a new/empty target so the restore does not overwrite live records. Keep the backup until row counts and application behavior are verified. If migrating from a non-PostgreSQL database, export/import the records with field mapping and validation rather than changing the existing models; this repository does not include a source SQLite/MySQL database or a source-specific data export.

### Render backend
Create a Render Blueprint from `render.yaml`. The service installs `backend/requirements.txt`, runs Alembic migrations at startup, serves the existing Flask WSGI app with Gunicorn, and exposes `/api/v1/health`.
Set `DATABASE_URL` manually in Render to the Supabase Session Pooler URL. The Blueprint marks it `sync: false` so the credential is not stored in the repository. Set `FRONTEND_URL` and `CORS_ORIGINS` to the exact Vercel production origin(s), without trailing slashes.

Required Render settings include `FLASK_ENV=production`, `DATABASE_URL`, `SECRET_KEY`, `JWT_SECRET_KEY`, `FRONTEND_URL`, `CORS_ORIGINS`, `JWT_COOKIE_SECURE=true`, `JWT_COOKIE_SAMESITE=None`, and `STORAGE_BACKEND=postgres`. The secret keys must be distinct, random values of at least 32 characters. Render generates these two keys in the Blueprint. Add the `MANAGER_INITIAL_*` variables temporarily for first-time bootstrap only, then remove the password variable.

### Vercel frontend
Import the repository into Vercel and set **Root Directory** to `frontend`, **Build Command** to `npm run build`, and **Output Directory** to `dist`. `frontend/vercel.json` supplies the SPA rewrite for deep links and refreshes.
Set the public build-time variable `VITE_API_BASE_URL` to `https://<your-render-service>.onrender.com/api/v1`. Do not add backend secrets or Supabase database credentials to Vercel. For local development the existing Vite proxy targets `http://127.0.0.1:5000`; the checked-in frontend `.env.example` documents the API URL.

After both services deploy, verify the Render health endpoint, visit the Vercel login page, refresh a deep route, and verify login/API requests in the browser. The refresh cookie requires HTTPS and the configured cross-site cookie settings for separate Vercel and Render domains.

See [Supabase schema and data migration](supabase/README.md), [Vercel deployment](docs/deployment-vercel.md), [Render deployment](docs/deployment-backend.md), and [backup and restore](docs/backup-and-restore.md) for detailed procedures.

---

## Automated Testing

### Backend (Pytest against PostgreSQL)
```powershell
cd backend
$env:FLASK_ENV="testing"
$env:TEST_DATABASE_URL="postgresql+psycopg://postgres:<password>@localhost:5432/dairyflow_test"
.\.venv\Scripts\python.exe -m pytest tests -v
```

### Frontend (TypeScript, Build & Vitest)
```powershell
cd frontend
npm run build
npm test
```

---

## Documentation Index

- [Architecture](docs/architecture.md)
- [Database Schema & ER Diagram](docs/database-schema.md)
- [API Documentation](docs/api-documentation.md)
- [Security Architecture & Limitations](docs/security.md)
- [Frontend Deployment (Vercel)](docs/deployment-vercel.md)
- [Backend Deployment (Render)](docs/deployment-backend.md)
- [Backup and Restore](docs/backup-and-restore.md)
- [Operations Guide](docs/operations-guide.md)

---

## System Architecture

```mermaid
flowchart LR
    U[Browser / Mobile<br/>Manager · Admin · Staff · Customer] -->|HTTPS + JWT / Cookie| FE[Vercel Frontend<br/>React 19 + TS + Vite]
    FE -->|/api/v1 REST| BE[Render Backend<br/>Flask 3.1 + Gunicorn]
    BE --> DB[(Supabase PostgreSQL<br/>SQLAlchemy + Alembic)]
    BE --> ST[Private Invoice Storage<br/>Postgres / S3 / R2]
    BE --> WA[Meta WhatsApp<br/>Business Cloud API]
```

---

## Troubleshooting

- **CORS / refresh cookie issues**: Ensure `FRONTEND_URL` and `CORS_ORIGINS` match the exact Vercel origin (no trailing slash), and set `JWT_COOKIE_SECURE=true` with `JWT_COOKIE_SAMESITE=None` in production.
- **Database connection failure**: Use the Supabase **Session pooler** URL with `?sslmode=require` and URL-encode special characters in the password.
- **Missing admin login on fresh deploy**: Run `flask --app wsgi:app bootstrap-manager --strict` with `MANAGER_INITIAL_*` environment variables set, then remove the password variable.

---

## Future Improvements

- Add GitHub Actions CI running Pytest, Vitest, and TypeScript builds on every pull request.
- Add automated scheduled reminders & payment status webhooks for WhatsApp Cloud API.
- Add customer-facing delivery calendar visualizations and downloadable annual statements.

---

## Author

**Keshaboina Karthik** — [GitHub](https://github.com/keshaboinakarthikyadav05-sketch) · [LinkedIn](https://www.linkedin.com/in/keshaboina-karthik-yadav-200510o)
