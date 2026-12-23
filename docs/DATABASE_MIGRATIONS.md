# Database migrations

Schema changes are made with [Alembic](https://alembic.sqlalchemy.org/) migrations in
`backend/alembic/versions/`. The database URL always comes from `DATABASE_URL`; no credentials
are stored in `alembic.ini`.

## Revisions

| Revision | What it does | Data |
|----------|--------------|------|
| `0001` baseline | The 20 tables exactly as the app created them before migrations existed | none |
| `0002` expand | Adds `organizations`, `users`, `organization_memberships`, `organization_invitations`, `user_sessions`, `auth_tokens`, `audit_logs`; adds a nullable, indexed `organization_id` (FK, `ON DELETE RESTRICT`) to all 20 business tables | If any business table has rows, creates one organization from `INITIAL_ORGANIZATION_*` and assigns every existing row to it |
| `0003` contract | `organization_id` becomes `NOT NULL`; supplier names and PO numbers become unique per organization instead of globally. Rows still without an organization go to the only organization if there is exactly one; otherwise the migration stops and lists them. The downgrade fails, changing nothing, if organizations now share a name or number | after `0002` |
| `0004` row-level security | Postgres only: `ENABLE` + `FORCE ROW LEVEL SECURITY` and a `tenant_isolation` policy on the 20 tenant tables. No-op on SQLite. Migrations run with `app.system = 'on'` (set in `alembic/env.py`) so they see every row (see MULTI_TENANCY.md) | after `0003` |
| `0005` jobs, files, notifications | New tables `background_jobs`, `worker_heartbeats`, `stored_files`, `notifications`; the last two get the row-level security policy on Postgres. Adds only; no existing data changes | after `0004` |
| `0006` exact money, PO currency, exchange rates | Prices and totals change from `FLOAT` to `NUMERIC(18,4)` (purchase orders, supplier listings, quotations). Purchase orders gain `currency` (backfilled from the quotation, else the organization's default; invalid codes fall back to the default) plus an exchange-rate snapshot (`org_currency`, `fx_rate`, `fx_rate_date`, `total_value_org`, empty for old orders). New table `exchange_rates` (row-level security). Suppliers gain `country` (set to `IN` where a GSTIN exists) and `tax_id`; buyer profiles gain `tax_id` and `delivery_country` | after `0005`; amounts converted exactly, tested |
| `0007` plans, usage, subscriptions, billing events, AI log | New tables `usage_counters`, `subscriptions`, `ai_usage_events` (row-level security) and `billing_events` (platform table, no tenant column). Organizations that existed before plan limits move from `starter` to `professional` so no current customer loses features | after `0006` |

No migration drops a table or deletes rows. `0002`'s downgrade removes only what `0002` added.

## How the app applies them

| `APP_ENV` | At startup |
|-----------|-----------|
| `development` | Upgrades to the latest revision automatically |
| `testing` | Builds the schema with `create_all` (fast, in-memory) |
| anything else (`staging`, `production`) | **Does not migrate.** Refuses to start if the schema is behind, with a message to run `alembic upgrade head` |

Production never migrates at startup because several API instances starting at once would race.
Run the migration once, as a deploy step, before the new version takes traffic.

## Commands (from `backend/`)

```bash
alembic upgrade head                 # apply all pending migrations
alembic current                      # show the database's revision
alembic history                      # list revisions
alembic downgrade -1                 # undo the last migration
alembic upgrade head --sql > out.sql # print the SQL instead of running it (for review)
```

## Upgrading a database that predates migrations

Databases created by earlier versions have tables but no `alembic_version`. The upgrade
(automatic in development; `python -c "from app.database.session import engine; from
app.database.migrate import upgrade_to_head; upgrade_to_head(engine)"` elsewhere) detects this,
creates the indexes the old startup sync never added, stamps the baseline `0001`, then applies
`0002`, all in **one transaction**.

Before upgrading a database that holds real data:

1. **Back it up** (`docs/BACKUP_AND_RECOVERY.md`; for SQLite, copy the `.db` file).
2. Set `INITIAL_ORGANIZATION_NAME` (and currency, timezone, country) to the company the existing
   data belongs to. Without it the organization is called "Default Organization"; it can be
   renamed later.
3. Upgrade a **copy** first and check row counts are unchanged.
4. Upgrade the real database.

## Safety properties (tested in `tests/test_migrations.py`, on SQLite and Postgres)

- An empty database upgrades to a schema identical to the models (`compare_metadata` is empty).
- A legacy database keeps every row; every row is assigned to the initial organization.
- Upgrading twice is a no-op.
- A failed upgrade leaves the database exactly as it was. Postgres DDL is transactional; for
  SQLite the migration engine takes over `BEGIN`, because Python's `sqlite3` driver otherwise
  commits before each `CREATE`/`ALTER`.
- Downgrading `0002` keeps all business rows.
- Production refuses to start on an old schema.

Run the Postgres variants against a disposable database:

```bash
docker run -d --name sci-test-postgres -e POSTGRES_PASSWORD=<pw> -e POSTGRES_DB=sci_test \
  -p 127.0.0.1:55432:5432 postgres:16-alpine
TEST_POSTGRES_URL=postgresql://postgres:<pw>@127.0.0.1:55432/sci_test python -m pytest tests/test_migrations.py
```

The tests drop and recreate the `public` schema of that database; never point
`TEST_POSTGRES_URL` at a database you want to keep.

## Writing a new migration

1. Change the models.
2. `alembic revision --autogenerate -m "short description"` against a database at head.
3. Read the generated file. Autogenerate misses data changes and renames, and on SQLite it emits
   batch (table rebuild) operations.
4. Constraint names follow Postgres's defaults (`<table>_<column>_fkey`, `<table>_<column>_key`,
   `ix_<table>_<column>`), set by the naming convention in `app/database/session.py`.
5. For changes that could break running code, expand first (add nullable, backfill), deploy,
   then contract (constraints, drops) in a later release.
6. Add a test to `tests/test_migrations.py` and run it on Postgres.

## Lessons from Phase 1

The development server runs with `--reload`. While the models were being edited it restarted on
half-finished code and added empty tables and columns to `demo.db`. No data was lost: after a
backup (`backend/demo.db.bak-20261223`), only those empty additions were removed, and the
database then upgraded normally. Stop dev servers that point at a database you care about
while editing models or migrations.
