# Architecture

This document records how the application is built today (the Phase 0 audit), the decisions
taken to turn it into a multi-tenant SaaS, and the roadmap. Each decision has its reason, so it
can be revisited when the facts change.

## 1. Current state (audit, 2026-12-23, `main` at a739582)

### Stack
| Layer | Today |
|-------|-------|
| API | FastAPI 0.141, one process, 66 endpoints under `/api/v1` in 18 router files |
| ORM | SQLAlchemy 2.0 (legacy `Query` API), sessions from `get_db()` per request |
| Database | SQLite in development, Postgres 16 in `docker-compose.yml`; psycopg2 |
| Schema management | `Base.metadata.create_all()` plus `add_missing_columns()` at startup. Alembic is in `requirements.txt` but has never been set up |
| Background work | One asyncio task (Fleetbase auto-sync), started in the API process |
| AI | OpenRouter (or OpenAI/Anthropic/mock) behind provider classes in `services/rag.py`, `services/embedding.py`, `services/agent/agent.py` |
| Vector search | Embeddings stored as JSON text in `document_chunks`; cosine similarity computed in Python over every chunk |
| ML | scikit-learn models trained on synthetic data, saved as `.pkl` |
| Frontend | React 19 + Vite, hash routing, `fetch` client with base `/api/v1`, no auth state |

### Data model
20 tables, **none with an owner or tenant column**. The tenant-owned graph:

```
buyer_profiles  agent_runs ─┐
components ─┬─ inventory_profiles             communication_messages
            ├─ supplier_components ─ suppliers ─┬─ supplier_listings
            ├─ supplier_scores ─────────────────┤─ documents ─ document_chunks
            ├─ rfqs ─ supplier_quotations ──────┘
            └─ purchase_orders ─┬─ shipments ─┬─ location_pings
                                │             └─ integration_event_receipts
                                ├─ supply_chain_events ─ prediction_history
                                └─ procurement_documents
```

### Findings that block multi-tenancy
| # | Finding | Impact |
|---|---------|--------|
| F1 | No authentication; every endpoint is public | Anyone who can reach the API can read and change everything |
| F2 | No tenant column on any table | No way to separate companies |
| F3 | `suppliers.supplier_name` and `purchase_orders.po_number` are globally unique | Two companies could not both have "Acme Ltd" or "PO-000001" |
| F4 | Queries are written directly in 16 route files and the services (`db.query(Model)…`) | Adding a filter by hand to every query would be easy to get wrong once |
| F5 | Vector search loads every chunk in the database and filters in Python | Cross-tenant retrieval risk, and O(all chunks) per question |
| F6 | Schema changes happen by `create_all` + additive sync at startup | No reviewable history, no rollback, unsafe with several API instances |
| F7 | Money and quantities are `Float` (`unit_price`, `total_value`, `price`, stock) | Rounding errors in totals; violates "no floating-point money" |
| F8 | The background task runs inside the API process with no tenant context | Would not scale out, and would need tenant context once data is split |
| F9 | Fleetbase webhooks are verified with one global secret | Fine for one company; needs per-tenant routing |
| F10 | CORS origins are hard-coded in `main.py` | Must come from configuration per environment |
| F11 | Excel component import has no size limit (supplier import does) | Memory exhaustion from a large upload |
| F12 | `npm run build` fails (`vite.config.ts` imports `defineConfig` from `vite`, which has no `test` key) | CI cannot use the standard build script |

Already sound and kept as is: Fleetbase webhook HMAC verification with replay window and
idempotent receipts; human approval before any message is sent; the agent's playbook fallback;
the RAG prompt treating documents as data; tests that never call paid services.

### Verified baseline
| Check | Result |
|-------|--------|
| `python -m pytest` | 270 passed |
| `npx vitest run` | 24 passed |
| `npx tsc -p tsconfig.app.json --noEmit` | clean |
| `npx vite build` | builds |
| `npm run build` | fails (F12); fixed in Phase 1 by importing `defineConfig` from `vitest/config` |

## 2. Decisions

### D1. Modular monolith, not microservices
One FastAPI application, split into modules (`auth`, `tenancy`, procurement, logistics, AI, …),
plus a separate worker process for long jobs. Nothing in the current workload needs separate
services; splitting later is easier from clean module boundaries than from a premature split.

### D2. Self-hosted authentication inside FastAPI
Options weighed:

| Option | For | Against |
|--------|-----|---------|
| Auth0 / Clerk | Mature, MFA and social login built in | Per-user cost, vendor lock-in, user data held outside our database, harder to run locally and in CI |
| Supabase Auth | Free tier, Postgres-native | Ties the database choice to Supabase; a second auth model to learn |
| Better Auth | Good library | TypeScript-only; our backend is Python |
| **Self-hosted (chosen)** | No vendor, runs offline and in CI, users live in our Postgres beside memberships | We own the security work, so it must follow standard practice exactly |

Design: scrypt password hashing (OWASP parameters; Argon2id would need a native dependency, and OWASP lists scrypt as the alternative); **server-side sessions** (a random token in an `HttpOnly`,
`Secure`, `SameSite=Lax` cookie, stored only as a SHA-256 hash, with expiry, idle timeout and
revocation) instead of long-lived JWTs, because sessions can be revoked instantly; CSRF
protection with a double-submit token on unsafe methods; single-use, expiring, hashed tokens for
email verification and password reset; login rate limiting per account and per IP. OAuth (Google,
Microsoft) and TOTP MFA plug into the same session model. Details: `docs/AUTHENTICATION.md`.

### D3. Shared schema, `organization_id` on every tenant-owned row
One database, one schema, an `organization_id` column on every tenant-owned table. Cheapest to
run and migrate; isolation is enforced in three layers:

1. **Membership resolution.** The active organization comes from the signed-in user's verified
   membership, never from a client-supplied id.
2. **Automatic ORM scoping (fixes F4).** Each request's session carries the organization id. A
   SQLAlchemy `do_orm_execute` hook adds `organization_id = :current` to every query on a
   tenant-owned model, including relationship loads; a `before_flush` hook stamps new rows and
   refuses rows that belong to another organization. A query on a tenant model **without** a
   tenant context raises an error (fail closed); system jobs must opt in explicitly.
3. **Postgres Row-Level Security** as a backstop. The app connects as a non-owner role, and each
   transaction sets `SET LOCAL app.current_org`, so a pooled connection cannot carry one tenant's
   context into another request.

Database-per-tenant was rejected: migrations and pooling multiply per customer, and nothing
needs that level of separation yet. It stays possible later for an enterprise tenant.

### D4. Suppliers are tenant-owned
A company's supplier list, quotes, documents and notes are private commercial data. Each
organization has its own supplier records; uniqueness of supplier names and PO numbers becomes
per organization (fixes F3). A shared public directory can be added later as a separate,
read-only table.

### D5. Alembic migrations, expand then contract
Alembic replaces `create_all` + `add_missing_columns` outside development (fixes F6):
1. `0001` baseline: the current 20 tables exactly as they are, so existing databases are
   stamped, not rebuilt.
2. `0002` expand: add users, organizations, memberships, invitations, sessions and audit log;
   add a **nullable** `organization_id` to every tenant table; create the initial organization
   (name from `INITIAL_ORGANIZATION_NAME`) and assign every existing row to it.
3. `0003` contract (only after the backfill is verified): `organization_id` becomes `NOT NULL`,
   with indexes and per-organization unique constraints.

No migration drops a table or deletes data. Details: `docs/DATABASE_MIGRATIONS.md`.

### D6. Exact decimals for money
`Float` money and quantity columns move to `Numeric` (F7) in their own migration, with
tests proving the totals are unchanged for existing rows. Every purchase order keeps its
original currency.

### D7. Regional rules as modules
GST/HSN and MSME logic stays, but behind a per-organization tax jurisdiction, so a company in
Germany never sees Indian GST.

## 3. Roadmap

| Phase | Scope | Exit check |
|-------|-------|------------|
| 0 | This audit and baseline | Done |
| 1 | Alembic; users, organizations, memberships; `organization_id` everywhere; backfill existing data | Done: copies of `dev.db` (196 rows) and `demo.db` (56) upgrade with no rows lost; 15 migration tests pass on SQLite and Postgres 16 |
| 2 | Registration, verification, login, sessions, password reset, RBAC | Done: 56 auth and organization tests |
| 3 | Automatic tenant scoping, RLS, tenant-aware routes, vector search and background jobs | Done: every business route needs a member and a permission; 27 isolation tests with two organizations (see MULTI_TENANCY.md). |
| 4 | Frontend sign-in, onboarding, organization switcher, members, settings | Done: sign-in, registration, email links, onboarding, workspace switcher, Team, Settings and Account pages; 37 frontend tests |
| 5 | Redis, worker process, object storage, notifications, observability | Done: database-backed job queue and worker (jobs run inside their organization), Redis rate limits, local/S3 storage, in-app notifications, request ids, JSON logs, Prometheus metrics, liveness/readiness (see OPERATIONS.md) |
| 6 | Currencies, time zones, units, regional tax, plans and entitlements | Done: exact decimal money with ISO 4217 currencies, a currency per order and an exchange-rate snapshot that later rate changes never alter, regional rules (generic plus India: GST, MSME, BIS), per-organization preferences (scoring weights, risk thresholds, AI model and on/off), plans and limits from a JSON file, Stripe and Razorpay checkout and verified webhooks (not yet run against the live providers), an AI request log (see SAAS_BILLING.md) |
| 7 | Production Docker, CI/CD, staging, backups | Done locally: production images (non-root, locked dependency versions), production compose with separate database roles, startup refusal of unsafe settings, smoke test, daily backups with a restore drill, deploy script with health wait. CI and deploy workflows written but not yet run on GitHub (see DEPLOYMENT.md, BACKUP_AND_RECOVERY.md, SECURITY.md) |
| 8 | Full verification with two organizations end to end | Definition of done met |
