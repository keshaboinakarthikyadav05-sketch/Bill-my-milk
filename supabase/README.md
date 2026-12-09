# Supabase PostgreSQL Setup and Migration

The Flask backend connects to Supabase PostgreSQL through SQLAlchemy and psycopg. The project does not use Supabase Auth, PostgREST, or a browser-side database client. Keep all database credentials on the backend.

## Schema

`schema.sql` is a PostgreSQL SQL export of the existing Alembic upgrade chain in `backend/migrations/versions/`. It includes the tables, constraints and indexes, PostgreSQL enums, schema/data migration statements, and Alembic's current revision. The Alembic migration files remain canonical for future changes.

For a new Supabase project, either:

1. Set `DATABASE_URL` to the Supabase Session Pooler connection string and run `flask --app wsgi:app db upgrade` from `backend/`; or
2. Run `schema.sql` once in the Supabase SQL Editor.

Do not run both methods on the same empty database. Do not run the schema script against an existing application database.

When adding an Alembic revision, regenerate the snapshot from the `backend/` directory:

```powershell
$env:FLASK_ENV="development"
.\.venv\Scripts\flask.exe --app wsgi:app db upgrade --sql > ..\supabase\schema.sql
```

Inspect the diff and verify regenerated SQL against a disposable PostgreSQL database before distributing it. Render automatically runs `flask --app wsgi:app db upgrade` at service startup.

## Existing PostgreSQL data

For an existing PostgreSQL deployment, create a custom-format backup while the source system is quiesced, then restore it to a fresh Supabase project/database. Use `pg_dump`/`pg_restore` from PostgreSQL client tools and the Supabase Session Pooler URL with `sslmode=require`. Example PowerShell commands are in the root [README](../README.md); generic backup/restore scripts are in `scripts/`.

Do not initialize the destination schema before a full database restore. Do not restore into a populated/live application database: restore can drop conflicting schema objects. Keep the source backup unchanged, verify row counts for every table, ensure the restored Alembic revision is current, then validate authentication, CRUD workflows, billing totals, reports, and stored invoice downloads before switching production traffic.

No SQLite/MySQL source database or database dump was present in the supplied project folder. If the actual source is not PostgreSQL, take a separate logical export, map values to the existing PostgreSQL schema without renaming fields, and reconcile row counts and relationships before cutover.
