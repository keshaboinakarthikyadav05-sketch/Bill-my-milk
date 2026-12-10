# Bill My Milk REST API Documentation (`/api/v1`)

Interactive OpenAPI/Swagger UI is served directly by the backend at `/api/v1/docs` and the machine-readable schema at `/api/v1/openapi.json`.

## Base URL & Authentication

- **Local Dev**: `http://localhost:5000/api/v1`
- **Production**: `https://<your-render-service>.onrender.com/api/v1`
- **Authentication**: `Authorization: Bearer <access_token>` header. Refresh tokens are stored in `HttpOnly` cookies (`billmymilk_refresh_token`) protected by `X-CSRF-TOKEN`.
- **Response Envelope**:
  ```json
  { "success": true, "message": "...", "data": { ... }, "meta": { "page": 1, "per_page": 20, "total": 100 } }
  ```
  Errors return `{ "success": false, "error": "Human-readable message", "code": "ERROR_CODE" }`.

## Endpoints by Module

### Authentication (`/api/v1/auth`)
- `POST /auth/login` — Authenticate Standard Portal (`admin`, `staff`, `customer`) using explicit `identifier_type` (`username` without `@`, `email` with strict domain check, or `whatsapp` exact 10-digit input normalized against stored `+91`/10-digit Indian phone numbers) + `identifier` + `password` (also supports legacy `username` field). Rejects `manager` accounts when `portal="standard"` (`403`) and directs them to `/manager/login`. Rate-limited (`15/min`) and account-locked after repeated failures (`423`). Rejects archived customers (`403 ACCOUNT_ARCHIVED`) and ambiguous identifiers (`409`).
- `POST /auth/google` — Authenticate existing authorized `admin`, `staff`, or `customer` accounts using a verified Google Identity Services ID token (`credential`). Verifies signature, issuer, audience (`GOOGLE_CLIENT_ID`), expiration, and `email_verified=true`; links `google_sub` cleanly without ever auto-creating accounts or trusting client roles. Rejects `manager` accounts (`403`). Rate-limited (`20/min`).
- `POST /auth/google/link` — Authenticated endpoint for non-manager users with a registered email to explicitly link their Google identity.
- `POST /auth/manager/login` — Dedicated Manager Portal authentication (`username` or `email` + `password`). Only `manager` accounts may authenticate here (`403` for `admin`/`staff`/`customer`).
- `POST /auth/manager/recovery-request` — Rate-limited recovery request endpoint logging audit metadata and returning documented CLI recovery instructions (`flask --app wsgi:app reset-manager-password`).
- `POST /auth/refresh` — Rotate refresh cookie in place (with short concurrency grace window for StrictMode / simultaneous requests) + issue new access token and `user` context (`X-CSRF-TOKEN` required).
- `POST /auth/logout` — Revoke active session in PostgreSQL and clear cookies.
- `GET /auth/me` — Return authenticated user context.
- `POST /auth/change-password` — Update password, clear `must_change_password`, revoke old sessions.
- `GET /auth/admin-setup-status` — Return `{ has_admin, public_setup_available: false, requires_manager_portal: true }`.
- `POST /auth/admin-setup` — Permanently disabled (`403 ADMIN_REGISTRATION_DISABLED`). Admins must be created by the Manager.

### Manager Portal (`/api/v1/manager`) — Strict Role `manager` Only
- `GET /manager/dashboard` — Admin account counts (`total_admins`, `active_admins`, `inactive_admins`) and recent admin provisioning summary. Managers have zero access to dairy operational data (`403` on all customer, staff, delivery, billing, payment, report, WhatsApp, and settings routes).
- `GET /manager/admins` — List Admin accounts (`q`, `status`, `page`, `per_page`).
- `POST /manager/admins` — Create a new Admin account (`full_name`, `email`, `username`, `mobile_number`, `password`, `confirm_password`, `status`, `require_change_on_login`).
- `GET /manager/admins/{id}` — Inspect Admin metadata and creator info.
- `POST /manager/admins/{id}/activate` | `deactivate` — Activate or deactivate Admin account (revokes active sessions on deactivation).
- `POST /manager/admins/{id}/reset-password` — Issue new Admin password, set `must_change_password`, and revoke Admin sessions.
- `GET /manager/activity-logs` — Paginated audit log of Manager actions.

### Admin & Reference (`/api/v1/admin`, `/api/v1/milk-types`, `/api/v1/settings`)
- `GET /admin/dashboard` *(admin)* — Live PostgreSQL KPIs (excluding deleted customers from active schedules), 14-day trend, staff completion, recent invoices/payments.
- `GET /admin/admins` *(admin)* — Read-only list of administrator accounts (`POST /admin/admins` and `POST /admin/admins/{id}/toggle-active` return `403 MANAGER_ONLY`).
- `GET /admin/audit-logs` *(admin)* — Paginated audit history (`entity_type`, `action`, `entity_id`).
- `GET /milk-types` *(admin, staff, customer)* / `POST /milk-types` *(admin)* — Manage configured milk categories.
- `GET /settings` *(admin, staff, customer)* / `PUT /settings` *(admin)* — Business details, UPI ID, invoice prefix, payment instructions.

### Customers, History & Pricing (`/api/v1/customers`)
- `GET /customers` *(admin, staff)* — Paginated search/filter (`q`, `status=all|active|inactive|deleted`, `staff_id`). Archived/deleted customers excluded by default; staff see only active non-deleted assigned customers.
- `POST /customers` *(admin)* — Create customer + auto-generate one-time temporary password (`RAHU98` rule).
- `GET /customers/{id}` *(admin, assigned staff)* — Customer details + live balance.
- `PATCH /customers/{id}` *(admin)* — Update profile, milk type, schedule, or service dates.
- `POST /customers/{id}/deactivate` | `reactivate` *(admin)* — Toggle status and revoke sessions on deactivation.
- `GET /customers/{id}/deletion-summary` *(admin)* — Counts of deliveries, invoices, payments, and outstanding balance prior to archiving.
- `DELETE /customers/{id}` *(admin)* — Soft-archive customer safely, revoke portal sessions & assignments, while preserving all historical deliveries, invoices, payments, and audit logs.
- `POST /customers/{id}/restore` *(admin)* — Restore an archived customer.
- `GET /customers/{id}/available-months` *(admin, assigned staff)* — Distinct historical consumption/billing months.
- `GET /customers/{id}/monthly-history?year=YYYY&month=M` *(admin, assigned staff)* — Authoritative full-month day-by-day sheet (`delivered`, `not_taken`, `missing`, `not_scheduled`) + summary + prior dues ledger breakdown.
- `GET /customers/{id}/balance-history` *(admin, assigned staff)* — Month-by-month billing & dues ledger summary.
- `GET /customers/{id}/payment-history`, `GET /customers/{id}/invoice-history`, `GET /customers/{id}/audit-history` *(admin)* — Customer financial, invoice, and audit records.
- `POST /customers/{id}/reset-password` *(admin)* — Issue temporary reset password.
- `GET /customers/{id}/prices` *(admin, self customer)* / `POST /customers/{id}/prices` *(admin)* — Effective-dated rate history.

### Staff & Assignments (`/api/v1/staff`, `/api/v1/assignments`, `/api/v1/staff-portal`)
- `GET /staff`, `POST /staff`, `GET /staff/{id}`, `PATCH /staff/{id}`, `POST /staff/{id}/reset-password`, `GET /staff/{id}/reports` *(admin)*
- `GET /assignments`, `POST /assignments` *(admin)* — Bulk assign/reassign customers to staff.
- `GET /staff-portal/dashboard` *(staff)* — Today's assigned count, morning/evening completed, pending, completion %.
- `GET /staff-portal/route?date=YYYY-MM-DD` *(staff)* — Staff member's ordered regular daily route merged with run status and per-customer completion/deliveries/balance for the selected IST date.
- `GET /staff-portal/route/available-customers?q=` *(staff)* — Searchable list of assigned customers indicating whether each customer is already in the regular route.
- `POST /staff-portal/route/items` *(staff)* — Insert an assigned customer into the regular route at a specified 1-based position (automatically re-sequences stops).
- `DELETE /staff-portal/route/items/{item_id}` *(staff)* — Remove a stop from the regular route and re-sequence remaining stops without modifying customer or financial records.
- `PUT /staff-portal/route/reorder` *(staff)* — Persist a complete reordered sequence of route item IDs atomically.
- `POST /staff-portal/route/start` *(staff)* — Start today's route run for the specified IST business date without altering the saved regular route sequence.
- `POST /staff-portal/route/completions` *(staff)* — Mark or unmark a customer stop as completed for the specified IST business date.

### Deliveries & Correction Requests (`/api/v1/deliveries`, `/api/v1/correction-requests`)
- `GET /deliveries` *(admin, staff)* — Filter by `date`, `date_from`, `date_to`, `session`, `status`, `customer_id`, `staff_id`.
- `GET /deliveries/pending` *(admin, staff)* — Unrecorded scheduled customers for `date` & `session`.
- `GET /deliveries/daily-summary` *(admin, staff)* — Morning/evening/total millilitres & litres.
- `POST /deliveries` *(admin, assigned staff)* — Record single entry (`delivered` with `quantity_ml > 0`, or `not_taken` with `0`). Rejects duplicates with `409`.
- `POST /deliveries/bulk` *(admin, assigned staff)* — Transactional all-or-nothing bulk save.
- `PATCH /deliveries/{id}/correct` *(admin)* — Correct quantity/status with mandatory `reason`.
- `GET /deliveries/{id}/audit` *(admin)* — Full before/after correction log.
- `GET /correction-requests` *(admin, self customer)*, `POST /correction-requests` *(customer)*, `POST /correction-requests/{id}/review` *(admin)*.

### Customer Portal (`/api/v1/customer-portal`)
- `GET /customer-portal/dashboard` *(customer)*
- `GET /customer-portal/consumption?year=YYYY&month=M` *(customer)*
- `GET /customer-portal/bills` *(customer)*
- `GET /customer-portal/payments` *(customer)*

### Billing, Invoices, Payments, Reports & WhatsApp
- `POST /billing/preview` *(admin)* — Dry-run calculation.
- `POST /billing/generate` *(admin)* / `POST /billing/generate-bulk` *(admin)* — Prevents duplicates (`409`).
- `GET /billing`, `GET /billing/{id}` *(admin, owning customer)*
- `POST /billing/{id}/recalculate` *(admin, draft only)*
- `POST /billing/{id}/finalize` *(admin)* — Locks immutable snapshot & builds private PDF.
- `POST /billing/{id}/adjust` *(admin)* — Add discount/surcharge without mutating original milk charges.
- `POST /billing/{id}/revise` *(admin)* — Creates v2 invoice while preserving original finalized invoice.
- `GET /invoices/{id}/download` *(admin, owning customer)* — Streams PDF or returns short-lived S3 signed URL (`?mode=signed_url`).
- `GET /payments` *(admin, authorized staff, self customer)*, `POST /payments` *(admin, authorized staff)*, `POST /payments/{id}/void` *(admin)*.
- `GET /reports/excel?type=...` *(admin; daily/morning/evening allowed for staff scoped to self)* — Generates `.xlsx` workbook.
- `GET /whatsapp/status`, `GET /whatsapp/logs`, `POST /whatsapp/preview-bulk`, `POST /whatsapp/send-invoice`, `POST /whatsapp/send-bulk`, `POST /whatsapp/logs/{id}/retry` *(admin)*.
- `GET /whatsapp/webhook`, `POST /whatsapp/webhook` *(Meta signed webhook)*.
- `GET /health` *(public)* — Liveness & PostgreSQL connectivity check.
