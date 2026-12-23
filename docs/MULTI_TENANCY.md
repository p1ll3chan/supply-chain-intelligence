# Multi-tenancy

Every business record belongs to exactly one **organization** (a customer company). One
organization must never see, change or link to another's data. This document explains how
that is enforced, how to write code that respects it, and what is not covered yet.

## Layers

Four independent layers. A bug in one is caught by the next.

| # | Layer | Where | What it stops |
|---|---|---|---|
| 1 | **Route guard** | `app/tenancy/guard.py`, attached to every business router in `app/api/__init__.py` | Anonymous access, non-members, suspended organizations, roles without the permission |
| 2 | **ORM scoping** | `app/tenancy/__init__.py` (`do_orm_execute`) | Any ORM read, update or delete returning or touching another organization's rows |
| 3 | **Write checks** | `app/tenancy/__init__.py` (`before_flush`) | Saving a row into another organization, moving a row between organizations, and **referencing** another organization's row by id (for example, a PO pointing at someone else's supplier) |
| 4 | **Row-level security** | Postgres, migration `0004` | SQL that bypasses the ORM: raw SQL, Core queries, column-only selects, future mistakes |

### 1. Route guard

`tenant_guard` runs before every handler on a business router:

1. It finds the session from the `sci_session` cookie (with CSRF on unsafe methods) or from an `Authorization: Bearer` header.
2. It loads the session's active organization and the user's membership in it. A user who is not a member, or an organization that is suspended, gets `403`. With no active organization the response is `409`.
3. It looks up the permission the route needs in `ROUTE_PERMISSIONS`. Every mutating route is listed explicitly. A `GET` defaults to `data:view`. If the user's role lacks the permission, the response is `403`.
4. It calls `set_tenant(db, org.id)` on the request's database session. FastAPI caches dependencies per request, so the handler receives the same session, already scoped.

**The organization always comes from the server-side session, never from the request.** No
endpoint accepts an `organization_id` from the client.

Two tests keep the table complete:
- `test_every_route_that_changes_data_has_a_permission_rule` fails if a new route has no rule.
- `test_every_business_route_requires_sign_in` fails if a new router is mounted without the guard.

### 2. ORM scoping

Every model that inherits `TenantOwned` has an `organization_id` column (NOT NULL since
migration `0003`). On each ORM `SELECT`, `UPDATE` or `DELETE`, a listener adds
`organization_id = <current org>` to every `TenantOwned` entity involved. That covers joins,
relationship lazy-loads, `session.get`, `count()` and bulk updates.

**It fails closed.** A session with no organization set raises `TenantContextMissing` instead
of returning everything.

### 3. Write checks

Before each flush:
- **New rows** get the session's organization. A row that names a different organization is refused.
- **Changing `organization_id`** on an existing row is refused.
- **Many-to-one references** (every `*_id` foreign key to a tenant-owned table) are checked: the referenced row must be visible in this organization, or `CrossTenantWrite` is raised. This catches code that stores an id taken from the request body without loading the object.

### 4. Row-level security (Postgres)

Each of the 20 tenant tables has `ENABLE` and `FORCE ROW LEVEL SECURITY` and this policy:

```sql
USING / WITH CHECK (
  current_setting('app.system', true) = 'on'
  OR organization_id = NULLIF(current_setting('app.current_org', true), '')::integer
)
```

The session sets `app.current_org` with `set_config(..., true)` at the start of every
transaction (`after_begin`). The `true` makes the setting **transaction-local**, so a pooled
connection never carries one request's organization into the next. With no organization set,
queries return zero rows and writes fail.

Tables with the policy: the 20 business tables (`0004`), `stored_files` and `notifications`
(`0005`), `exchange_rates` (`0006`), and `usage_counters`, `subscriptions` and `ai_usage_events`
(`0007`). `billing_events` is a platform table: a payment provider's webhook arrives before
anyone knows which organization it concerns, so it is written in system scope and the
subscription change itself is then made inside the organization's scope.

**Requirement:** the API must connect as an ordinary role, without `SUPERUSER` or `BYPASSRLS`.
Those attributes skip every policy. `FORCE` makes the table owner subject to RLS as well, but
the role that runs migrations should still be separate from the application's role. See
DEPLOYMENT.md ("Database roles").

SQLite has no RLS. Local development and the default test run rely on layers 1–3.

## Writing code

| Situation | Do |
|---|---|
| A request handler | Nothing. The guard has already scoped `db`. |
| A background job | `enqueue(db, kind, payload)` inside the request: the job runs as the request's organization (OPERATIONS.md) |
| A script working on one organization | `with tenant_scope(db, org_id): ...` |
| A job that must work across organizations (finding which organization owns a webhook, listing work for every organization) | `with system_scope(db): ...` Keep it short, return `(organization_id, id)` pairs, then do the actual work inside `tenant_scope`. |
| A new business table | Inherit `TenantOwned`, add it to `TENANT_TABLES` in the next migration with the RLS policy, and add it to the isolation tests |
| Raw SQL or a Core query | Avoid. ORM scoping does not apply to it. On Postgres, RLS still restricts it, but on SQLite nothing does. |

Unique constraints on business data must include `organization_id`. Two organizations may
both have a supplier called "Kaveri Weaves", and both start numbering at `PO-000001`.

### Examples in the code

- **Fleetbase webhook** (`services/fleetbase_sync.py`): `_find_shipment` runs under `system_scope` to find the shipment for the external order id. Processing then runs under `tenant_scope(shipment.organization_id)`. An unknown order is ignored and nothing is stored. The PO-number fallback is used only when exactly one PO in the whole system matches. Two organizations can share `PO-000001`, so the fallback never guesses.
- **Fleetbase autosync** (`services/fleetbase_autosync.py`): lists `(organization_id, po_id)` under `system_scope`, then syncs each PO inside its organization.
- **AI agent** (`services/agent/`): runs on the request's scoped session. Each tool also needs a permission (`TOOL_PERMISSIONS`), so the agent can never do more than the member who started it.
- **Vector search** (`services/vector_search.py`): the query is scoped, and every chunk is checked again before its text can reach a model.
- **Scripts**: `reembed_documents.py` loops over organizations, and `seed_demo.py` seeds inside the demo organization.

## Tests

`backend/tests/test_tenant_isolation.py` creates two organizations and runs the full workflow
in each, through the API: component, suppliers, RFQ, quote, scores, PO, shipment, GPS ping,
document, buyer profile, paperwork and agent run. Then:

- Lists show only the caller's data.
- About 30 calls naming the other organization's ids (get, update, delete, nested routes, RAG search and query, predictions, tracking) return nothing and change nothing.
- Creating records that point at the other organization's component, supplier or quotation is refused.
- Vector search never returns the other organization's documents.
- Roles: a viewer cannot create, an officer cannot approve, and logistics can record pings but not create POs.
- The agent's tools respect permissions.
- A signed webhook updates only the owning organization, and an ambiguous PO number is ignored.
- Autosync jobs carry their organization.
- Code without an organization cannot read tenant data.
- With Postgres: raw SQL sees only the current organization, sees nothing without one, cannot write across organizations, and the setting does not outlive its transaction.

The rest of the suite runs as the owner of a default organization (`tenant` fixture in `conftest.py`).

Mutation checks: with ORM scoping switched off, 11 isolation tests fail. With the reference
check switched off, the direct reference test fails.

### Running on Postgres

```bash
TEST_DATABASE_URL=postgresql://postgres:…@127.0.0.1:55432/sci_test \
TEST_POSTGRES_URL=postgresql://postgres:…@127.0.0.1:55432/sci_migrations \
  ./venv/bin/python -m pytest
```

`TEST_DATABASE_URL` must point to a disposable database (its `public` schema is dropped). The
schema is built by the real migrations, and the app connects as a generated non-superuser
role, so RLS actually applies. `TEST_POSTGRES_URL` is a second disposable database for the
migration tests.

## Known limitations

- **ML models are shared.** `POST /ml/train` trains on synthetic data, and the trained model is used by every organization. It reads no tenant data, but training is restricted to owners and admins. Per-organization models are future work.
- **One Fleetbase account.** The Fleetbase API key and webhook secret are global settings. Webhooks are routed to the right organization by order id, but every organization shares one Fleetbase workspace. Per-organization integration credentials belong with Phase 6.
- **The ORM does not scope Core queries or column selects on raw `Table` columns.** Only RLS covers them, and only on Postgres. Production must use Postgres.
