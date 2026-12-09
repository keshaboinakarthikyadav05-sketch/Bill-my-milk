# PostgreSQL Backup & Restore Procedure

## 1. Backup Schedule
- **Managed Automated Snapshots**: Configure Supabase database backups/point-in-time recovery for the project's plan and retention needs.
- **Off-Site Encrypted Logical Backups**: Run `scripts/backup_postgres.sh` daily at 02:00 IST (`20:30 UTC`) and upload the `.dump` + `.sha256` files to private S3/R2 cold storage with versioning enabled.
- **Retention**: Keep 7 daily, 4 weekly, and 12 monthly logical dumps alongside continuous invoice PDF object versioning in S3.

## 2. Manual Backup Command
```bash
export DATABASE_URL="postgresql://<user>:<password>@<supabase-session-pooler-host>:5432/postgres?sslmode=require"
./scripts/backup_postgres.sh ./backups
```
This runs `pg_dump --format=custom --no-owner --no-privileges` and writes a SHA-256 verification file.

## 3. Restore Procedure
1. Create a fresh/empty target PostgreSQL database or confirm a maintenance window and verified backup before restoring over existing data.
2. Verify dump integrity and restore using `scripts/restore_postgres.sh`:
   ```bash
   export TARGET_DATABASE_URL="postgresql://<user>:<password>@<supabase-session-pooler-host>:5432/postgres?sslmode=require"
   ./scripts/restore_postgres.sh ./backups/dairyflow_YYYYMMDDTHHMMSSZ.dump
   ```
   The restore script cleans conflicting objects. Do not run it against a live database unless replacing that database is intentional and a tested backup exists.

## 4. Post-Restore Verification Checklist
1. Confirm Alembic revision matches the application release:
   ```bash
   cd backend
   FLASK_ENV=production DATABASE_URL="$TARGET_DATABASE_URL" flask --app wsgi:app db current
   ```
2. Verify critical row counts (`users`, `customers`, `daily_consumption`, `monthly_bills`, `payments`, `audit_logs`):
   ```sql
   SELECT 'users' AS tbl, COUNT(*) FROM users
   UNION ALL SELECT 'customers', COUNT(*) FROM customers
   UNION ALL SELECT 'daily_consumption', COUNT(*) FROM daily_consumption
   UNION ALL SELECT 'monthly_bills', COUNT(*) FROM monthly_bills
   UNION ALL SELECT 'payments', COUNT(*) FROM payments;
   ```
3. Hit `/api/v1/health` and verify a finalized invoice PDF downloads cleanly from private S3 storage.
4. Schedule a monthly restore drill into a staging PostgreSQL database to verify backups remain restorable.
