# Operations

How the running system is put together, and how to watch it. Deployment itself (images,
CI/CD, staging) is in DEPLOYMENT.md, which comes in Phase 7.

## Processes

| Process | Command | Scale | Needs |
|---|---|---|---|
| API | `uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers` | Any number, behind a load balancer | Database; Redis when more than one API process runs; storage |
| Worker | `python -m app.worker` | One or more | Database; storage; Fleetbase if configured |
| Database | Postgres 16 | One primary | See DATABASE_MIGRATIONS.md and MULTI_TENANCY.md (the app role must not be a superuser) |
| Redis | Redis 7 | One | Nothing persistent: it only holds rate-limit counters |
| Object storage | Any S3-compatible bucket | Managed | Private bucket; the app needs get, put, delete and head-bucket |

`docker-compose.yml` runs all of these for development (`db`, `redis`, `backend`, `worker`).

## Background jobs

Jobs live in the `background_jobs` table. Each one is inserted **in the same transaction** as
the change that needs it, so it exists exactly when that change is committed. A rolled-back
request leaves no job behind, and a committed one is never lost.

| Kind | Runs as | What it does |
|---|---|---|
| `email.send` | The organization | Notification emails (for example "PO-000123 needs approval") |
| `fleetbase.sync_open` | Platform | Every `FLEETBASE_SYNC_SECONDS`: queues one `fleetbase.sync_po` per open Fleetbase delivery |
| `fleetbase.sync_po` | The PO's organization | Pulls the order's state from Fleetbase and applies it like a webhook would |

**How a job runs:**
- **Claiming:** a worker claims a due job with a compare-and-set on its status and attempt count, so two workers never run the same attempt. A test on Postgres has 4 workers race over 40 jobs, and each job runs exactly once.
- **Leases:** a claim lasts `JOB_LEASE_SECONDS`. If a worker dies mid-job, the job becomes due again when its lease runs out.
- **Tenant context:** each job runs inside `tenant_scope(organization_id)`, or `system_scope` for platform jobs. The same isolation rules as a request apply (MULTI_TENANCY.md).
- **Retries:** a failure retries after 10s, 20s, 40s and so on, capped at an hour, with jitter. After `JOB_MAX_ATTEMPTS` the job is `dead` and keeps its `last_error`.
- **At least once:** a job can run twice after a crash, so handlers must be safe to repeat. Applying the same Fleetbase state twice changes nothing. A repeated email is the worst case.
- **Scheduling:** periodic jobs use an idempotency key per time slot, so several workers schedule each slot once.
- **Cleanup:** finished jobs are deleted after 7 days. Dead jobs are kept until someone looks at them.

**Not queued on purpose:** account emails (verification, password reset, invitations) are
sent directly in the request. Their bodies contain single-use tokens, which should not sit in
a database table in plain text.

### Looking at jobs

```sql
-- what is waiting, running or stuck
SELECT status, kind, count(*) FROM background_jobs GROUP BY 1, 2 ORDER BY 1, 2;
-- failures to look at
SELECT id, kind, organization_id, attempts, last_error, finished_at
FROM background_jobs WHERE status = 'dead' ORDER BY id DESC LIMIT 20;
-- retry a dead job after fixing the cause
UPDATE background_jobs SET status = 'queued', attempts = 0, run_at = now(), last_error = NULL WHERE id = 123;
```

Run due jobs once and exit (for a cron-style setup, or to catch up by hand):
`python -m app.worker --burst`.

### Without a worker

Small single-process setups can skip the worker. Set `RUN_SCHEDULER_IN_API=true` so the API
polls Fleetbase itself. Notification emails then wait in the queue until a worker runs.
`/health/ready` reports `workers: none (jobs will wait)`. With a worker running, leave
`RUN_SCHEDULER_IN_API` off, or deliveries are polled twice.

## Redis

`REDIS_URL` makes the sign-in rate limit shared across API processes, using one-minute fixed
windows. Without Redis, each process counts on its own. That is fine for one process, but N
processes allow N times the limit.

If Redis becomes unreachable, the limiter falls back to in-process counting and logs a
warning. It does not lock everyone out. `/health/ready` reports the failure, so the load
balancer and alerts see it. Per-account lockout after repeated wrong passwords is stored in
the database and does not depend on Redis.

## File storage

- **Backends:** `STORAGE_BACKEND=local` writes under `STORAGE_LOCAL_PATH` (development, one server). `s3` uses any S3-compatible service through `S3_*`. AWS gets server-side encryption requested on every object.
- **Keys:** every key is `org/<organization_id>/<purpose>/<random>/<file name>`.
- **Downloads:** files are served only through a tenant-scoped `stored_files` row. Each download re-checks the key prefix against the organization and compares the SHA-256, so a tampered file is refused (502).
- **Where it's used today:** original BOM spreadsheets (`purpose=bom_import`) are kept when a BOM is imported, listed at `GET /api/v1/files`, and downloaded from `GET /api/v1/files/{id}/download`.
- **Size limit:** `MAX_UPLOAD_MB` (default 20). Also set a body-size limit at the reverse proxy.
- **Tested against:** a real S3-compatible server (SeaweedFS) in the test suite (`TEST_S3_*` variables below). AWS S3 itself, R2 and B2 have not been tried.
- **Backups:** back up the bucket together with the database. See BACKUP_AND_RECOVERY.md (Phase 7).

## Notifications

- **Storage:** in-app notifications are per member, in the `notifications` table, with the same row-level security as other tenant data. Recipients are chosen by permission, so a role change changes who hears about what.

| Event | Who | Email |
|---|---|---|
| New PO waiting for approval | Members who can approve POs | Yes (queued) |
| Supplier delay, quality failure, transit or warehouse delay (from the app or from Fleetbase) | Logistics and approvers | No |
| Someone accepted an invitation | Members who manage the team | No |

- **Web app:** shows them under the bell in the sidebar, refreshing every minute.
- **API:** `GET /api/v1/notifications`, `POST /api/v1/notifications/{id}/read` and `POST /api/v1/notifications/read-all`. Members only ever see their own.

## Logs

- **Format:** `LOG_FORMAT=json` writes one JSON object per line: time, level, logger, message, `request_id`, and on access lines `method`, `path`, `status`, `duration_ms`, `organization_id` and `user_id`.
- **Text output:** the default text format appends `[req=<id>]`.
- **Request IDs:** each request gets an id. A valid incoming `X-Request-ID` (8–64 letters, digits, `.`, `_`, `-`) is kept, so one id can follow a request through a proxy. Anything else is replaced. The id is returned in the `X-Request-ID` response header, which also appears in browser developer tools.
- **Secrets:** tokens are never logged outside development and testing. In other environments the log email backend withholds email bodies.

## Metrics

`GET /api/v1/metrics` serves Prometheus metrics. Set `METRICS_TOKEN` to require
`Authorization: Bearer <token>`, or block the path at the proxy.

| Metric | Labels | Meaning |
|---|---|---|
| `sci_http_requests_total` | method, route, status | Requests, by route template (`/purchase-orders/{po_id}`), not by id |
| `sci_http_request_duration_seconds` | method, route | Latency histogram |
| `sci_jobs_finished_total` | kind, status | Job outcomes: `done`, `queued` (will retry), `dead` |
| `sci_jobs` | status | Jobs in each status right now |
| `sci_workers_alive` | — | Workers with a heartbeat in the last two minutes |

Suggested alerts:
- `sci_workers_alive == 0` for 5 minutes.
- `increase(sci_jobs_finished_total{status="dead"}[1h]) > 0`.
- `sci_jobs{status="queued"}` growing for 15 minutes.
- A 5xx rate above 1% of requests.
- p95 latency above 2s.

## Health checks

| Endpoint | Use for | Checks |
|---|---|---|
| `/api/v1/health/live` | Liveness (restart the process if it fails) | Nothing external; the process answers |
| `/api/v1/health/ready` | Readiness (take out of the load balancer) | Database; schema at the latest migration; Redis if configured; storage. 503 if any fails. Reports live workers without failing on them |
| `/api/v1/health` | Older summary, kept for compatibility | Database |

## Running the platform tests

The default `pytest` run needs nothing extra. Postgres, Redis and S3 tests run when given
disposable services:

```bash
TEST_DATABASE_URL=postgresql://postgres:…@127.0.0.1:55432/sci_test \
TEST_POSTGRES_URL=postgresql://postgres:…@127.0.0.1:55432/sci_migrations \
TEST_REDIS_URL=redis://127.0.0.1:56379/0 \
TEST_S3_ENDPOINT_URL=http://127.0.0.1:58333 TEST_S3_ACCESS_KEY_ID=… TEST_S3_SECRET_ACCESS_KEY=… \
  ./venv/bin/python -m pytest
```

The S3 tests create and delete their own bucket. The Postgres databases are wiped.

## Not done yet

- **Error tracking** (Sentry or similar) and **tracing** (OpenTelemetry) are not wired in. Request ids in logs are the way to follow a request for now.
- **Notification preferences:** there is no per-member opt-out yet. Email goes only for approvals.
- **Supplier messages** still go to the outbox and are never sent automatically. That is deliberate and unchanged.
- **The ML model** used for arrival forecasts is still trained in the API process (`POST /ml/train`), not by a job.
