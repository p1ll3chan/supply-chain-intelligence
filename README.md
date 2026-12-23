# Supply Chain Intelligence System

A procurement co-pilot for manufacturers: import your bill of materials, find and rank suppliers
from your own priorities, let an AI agent place the order and draft the paperwork, then track the
delivery live on a map, with arrival forecasts and stock-out warnings.

It is built for Indian B2B buying (GST, HSN codes, MSME payment rules, IndiaMART / TradeIndia /
GeM / Udyam sourcing) but works for any industry.

![System architecture](./asset/asset_1.png)

## What you can do

| Page | What it does |
|------|--------------|
| **Components** | Import a BOM from Excel; see quantities and need-by dates |
| **Supplier Intelligence** | Suppliers ranked by weighted scores, a per-metric breakdown, and an **AI report** on any supplier (labelled FACT / INTERPRETATION, with the model that wrote it) |
| **Order Assistant** (on Supplier Intelligence) | The agent **finds suppliers**, recommends one for your buyer profile with risk flags from documents (e.g. a strike), **places the order**, drafts the **purchase order and email**, and sends only after you approve |
| **Purchase Orders** | Every order, status and value, in the quote's currency (₹ with Indian grouping) |
| **Deliveries** | **Live map** of every inbound delivery: pickup, dropoff, driver trail and position, progress and ETA vs need-by date. Set up a delivery by clicking the map, assign a driver, dispatch, mark delivered or report a failed attempt |
| **Arrival Prediction** | Will it arrive before you need it? ML forecast, forecast history, and a what-if simulation |
| **Inventory Risk** | Does stock run out before the delivery lands, and how much production is exposed |

Light and dark themes, works down to phone width.

## Quick start

Requires Python 3.14 and Node 24 (the versions CI and the images use).

```bash
# Backend (http://localhost:8000, API docs at /docs)
cd backend
python -m venv venv && source venv/bin/activate
pip install -r requirements-dev.lock   # exact tested versions, plus pytest
cp .env.example .env        # then set DATABASE_URL (below); all keys are optional
uvicorn app.main:app --reload --port 8000
python -m app.worker        # in a second terminal: notification emails, Fleetbase polling
```

```bash
# Frontend (http://localhost:3000, proxies /api to the backend)
cd frontend
npm install
npm run dev
```

`.env.example` points `DATABASE_URL` at the Docker Postgres service. For a plain local run, set
`DATABASE_URL=sqlite:///./dev.db` in `.env`. In development the database is migrated to the
latest schema at startup (see [docs/DATABASE_MIGRATIONS.md](docs/DATABASE_MIGRATIONS.md)), keeping
existing data: it is assigned to one organization named by `INITIAL_ORGANIZATION_NAME`.

Open http://localhost:3000 and create an account. With the default `EMAIL_BACKEND=log`, emails
are printed in the backend's output instead of sent: open the confirmation link from there, sign
in, and set up your company's workspace. To get into an organization that has no members yet
(your existing data, or the demo), print an invitation link for yourself:

```bash
cd backend
python scripts/invite_member.py <organization-slug> you@example.com
```

Or run everything (Postgres, Redis, API, worker) with Docker, for development:

```bash
docker compose up --build
```

For staging and production (built images, separate database roles, nginx, backups) see
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

### Try it with sample data

A ready-made scenario (a garment maker in Bengaluru buying cotton fabric, two quoted suppliers,
a delivery stalled on the road) goes into a separate `demo.db`, leaving your data untouched:

```bash
cd backend
DATABASE_URL=sqlite:///./demo.db OPENAI_API_KEY= TAVILY_API_KEY= python scripts/seed_demo.py
DATABASE_URL=sqlite:///./demo.db uvicorn app.main:app --reload --port 8000
DATABASE_URL=sqlite:///./demo.db python scripts/invite_member.py asha-garments-demo you@example.com
```

Then sign up (or sign in) with that address and open the printed invitation link.

In the Claude Code desktop app the same is available as the `backend-demo` launch entry
(`.claude/launch.json`), which also points the AI at a free model so sample data is all that ever
reaches it.

## Configuration (`backend/.env`)

Everything is optional. Without a key, each feature falls back instead of failing: reports become
a summary built from the supplier's scores, the agent runs a built-in step-by-step playbook, and
delivery tracking works from pings you post.

| Setting | Used for |
|---------|----------|
| `OPENROUTER_API_KEY` | All AI: supplier reports, the agent and document search. Needs credit on the OpenRouter account |
| `OPENROUTER_REPORT_MODEL` | Report model, default `anthropic/claude-haiku-5.5` |
| `OPENROUTER_AGENT_MODEL` | Agent model, default `anthropic/claude-sonnet-5.5` |
| `OPENROUTER_EMBEDDING_MODEL` | Embeddings, default `openai/text-embedding-3-small` |
| `LLM_PROVIDER` | `auto` (OpenRouter when its key is set), `openai`, `anthropic` or `mock` |
| `TAVILY_API_KEY` | Live web search in supplier reports |
| `FLEETBASE_API_URL`, `FLEETBASE_API_KEY` | Delivery execution through [Fleetbase](docs/FLEETBASE.md) |
| `FLEETBASE_SYNC_SECONDS` | Poll active Fleetbase deliveries every N seconds (default 20, 0 = off) |
| `DATA_GOV_IN_API_KEY` | Udyam / MSME supplier data from data.gov.in |
| `BUYER_COMPANY_NAME`, `BUYER_JURISDICTION` | Printed on generated paperwork (`BUYER_JURISDICTION` only for Indian workspaces) |
| `AI_ALLOWED_MODELS` | Comma-separated models workspaces may choose in Settings → Preferences (default: the two models above) |
| `PLANS_FILE` | Plans and limits (default `backend/app/billing/plans.json`; see [docs/SAAS_BILLING.md](docs/SAAS_BILLING.md)) |
| `BILLING_PROVIDER` and `STRIPE_*` / `RAZORPAY_*` | Online plan changes. Empty = plans are changed by staff with `scripts/set_plan.py` |

After changing the embedding model, re-embed stored documents (vectors from different models
cannot be compared): `python scripts/reembed_documents.py`.

## How it works

- **Supplier ranking.** Quotes are normalised to 0–100 per metric (price, lead time, quality,
  MOQ, payment terms, financial stability, capacity, sustainability) and weighted. The Order
  Assistant's recommendation also weighs the buyer's priorities, required certifications,
  MSME preference, distance, and risk language found in supplier documents.
- **AI reports.** Supplier scores, the most relevant document chunks (vector search) and web
  results are combined into one prompt. If the model or search is unavailable, the report says
  so in a notice and falls back to a score-based summary that invents nothing.
- **Agent.** Tool calling over supplier discovery, recommendation, RFQs, paperwork, messaging,
  tracking and disruption assessment. Everything it produces is a draft; emails are sent only
  after a person approves them. If the AI model cannot be reached, it falls back to the playbook.
- **Paperwork.** RFQ letters, NDAs, supply agreements and purchase orders following common Indian
  practice. GST on a PO comes from the item's HSN code; codes the app has no rate for get no
  estimate rather than a guessed one.
- **Delivery tracking.** Location pings (from Fleetbase drivers or any GPS source) give progress,
  ETA and stall detection; a stall raises a `TRANSIT_DELAY` event that re-runs the arrival
  forecast. With Fleetbase, dispatch and delivery update the purchase order automatically.
- **Arrival ML.** Regression for days to arrival and classification for lateness, selected by
  cross-validation. Risk: LOW < 0.3 ≤ MEDIUM ≤ 0.7 < HIGH delay probability.

## API

All endpoints are under `/api/v1`; full interactive docs at `http://localhost:8000/docs`.

| Area | Endpoints |
|------|-----------|
| Components | `POST /components/import`, `GET /components`, `GET /components/{id}` |
| Suppliers & sourcing | `POST /components/{id}/discover-suppliers`, `GET /components/{id}/suppliers`, `POST /sourcing/import`, `POST /sourcing/components/{id}/discover`, `GET /sourcing/suppliers[/{id}]` |
| Scoring & recommendations | `POST /components/{id}/score-suppliers`, `GET /components/{id}/supplier-ranking`, `GET /components/{id}/recommendations` |
| Buyers | `GET\|POST /buyers`, `GET\|PATCH /buyers/{id}` |
| RFQs | `POST /rfqs`, `POST /rfqs/{id}/send`, `POST /rfqs/{id}/response` |
| Supplier intelligence (RAG) | `POST /suppliers/documents`, `GET /suppliers/{id}/documents`, `POST /suppliers/{id}/search`, `POST /suppliers/{id}/query` |
| Purchase orders | `POST\|GET /purchase-orders`, `GET\|DELETE /purchase-orders/{id}`, `PATCH /purchase-orders/{id}/status`, `GET /purchase-orders/quotations/by-supplier/{component_id}/{supplier_id}` |
| Paperwork & messages | `POST\|GET /paperwork`, `GET /paperwork/{id}`, `PATCH /paperwork/{id}/status`, `GET /messages`, `POST /messages/inbound`, `POST /messages/{id}/approve`, `POST /messages/{id}/send` |
| Agent | `POST\|GET /agent/runs`, `GET /agent/runs/{id}` |
| Tracking & disruptions | `POST /purchase-orders/{id}/shipment`, `POST /shipments/{id}/pings`, `GET /purchase-orders/{id}/tracking`, `GET /purchase-orders/{id}/disruption` |
| Deliveries & Fleetbase | `GET /deliveries`, `GET\|POST /integrations/fleetbase/drivers`, `POST /purchase-orders/{id}/fleetbase-order\|-sync\|-dispatch\|-complete\|-fail`, `POST /integrations/fleetbase/webhook`, `GET /integrations/fleetbase/status` |
| Workspace | `GET\|PUT /organizations/current/preferences`, `GET /organizations/current/preferences/options`, `GET\|POST /exchange-rates`, `GET /exchange-rates/convert`, `DELETE /exchange-rates/{id}` |
| Plan & billing | `GET /billing`, `GET /billing/ai-usage`, `POST /billing/checkout`, `POST /billing/portal`, `POST /billing/webhooks/stripe`, `POST /billing/webhooks/razorpay` |
| Arrival & risk | `POST /ml/train`, `GET /ml/purchase-orders/{id}/prediction`, `POST\|GET /purchase-orders/{id}/events`, `GET /purchase-orders/{id}/prediction-history`, `GET /purchase-orders/{id}/inventory-risk` |

**PO status flow:** DRAFT → APPROVED → PLACED → IN_PROGRESS → DELIVERED, or CANCELLED from any
active state. Only DRAFT or CANCELLED orders can be deleted.

## Testing

```bash
cd backend && python -m pytest        # 473 tests on SQLite (9 need Postgres or Redis)
cd frontend && npm run lint && npx vitest run && npm run build
```

Set `TEST_DATABASE_URL` (and `TEST_POSTGRES_URL`, `TEST_REDIS_URL`) to also run the
row-level-security, migration and Redis tests on real services, as CI does
(`.github/workflows/ci.yml`).

Tests use an in-memory SQLite database and never call outside services: AI, search and
Fleetbase keys are blanked, and Fleetbase is replaced by a mock HTTP transport.

| Backend area | Tests |
|--------------|------:|
| Platform: sourcing, buyer ranking, paperwork, agent, tracking, disruption | 42 |
| Fleetbase: orders, signed webhooks, sync, dispatch, drivers, auto-sync | 39 |
| RAG and AI providers, report fallbacks, OpenRouter wiring | 49 |
| Supply chain events, ML, inventory risk | 50 |
| Quotations, purchase orders, scoring, RFQs, suppliers, components | 60 |
| Order Assistant and GST, end-to-end workflow, health, schema sync | 30 |
| **Total** | **270** |

## Project layout

```
backend/
  app/api/routes/     HTTP endpoints, one file per area
  app/services/       business logic (scoring, RAG, agent, paperwork, tracking, Fleetbase sync)
  app/integrations/   Fleetbase client and webhook signature check
  app/ml/             arrival models (trained on synthetic data)
  scripts/            seed_demo.py, reembed_documents.py
  tests/
frontend/src/
  components/         one file per page, plus the map, Order Assistant and shared UI
  api/                typed API client
docs/
  PLATFORM.md         product, data sources, safety rules, roadmap
  FLEETBASE.md        Fleetbase setup, webhook security, Deliveries page
```

## Documentation

| Topic | Document |
|-------|----------|
| How the system fits together and the SaaS roadmap | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Keeping customers' data apart | [docs/MULTI_TENANCY.md](docs/MULTI_TENANCY.md) |
| Accounts, sessions, roles | [docs/AUTHENTICATION.md](docs/AUTHENTICATION.md) |
| Schema changes | [docs/DATABASE_MIGRATIONS.md](docs/DATABASE_MIGRATIONS.md) |
| Money, plans and payments | [docs/SAAS_BILLING.md](docs/SAAS_BILLING.md) |
| Running in staging and production, CI/CD | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) |
| Backups and restores | [docs/BACKUP_AND_RECOVERY.md](docs/BACKUP_AND_RECOVERY.md) |
| Security controls and known gaps | [docs/SECURITY.md](docs/SECURITY.md) |
| Definition of done, checked with two organizations | [docs/VERIFICATION.md](docs/VERIFICATION.md) |
| Jobs, storage, logs, metrics, health | [docs/OPERATIONS.md](docs/OPERATIONS.md) |
| Fleetbase delivery integration | [docs/FLEETBASE.md](docs/FLEETBASE.md) |

## Known limitations

- **Arrival forecasts are trained on synthetic data** and are not reliable for real trips yet.
- **Supplier emails are not delivered.** Approved messages are recorded in the app's outbox.
  Account emails (verification, invitations, notifications) go out by SMTP when it is configured;
  this has been checked with a local mail catcher, not yet a real mail service.
- **No reorder-quantity (ROQ) feature.** Supplier recommendations and stock-out forecasts exist;
  suggested order quantities do not.
- **No ordering on supplier websites.** Orders go out by email.
- **Fleetbase webhooks need a public URL.** Locally, auto-sync polling covers for them.
- **Online payments have not been run against live Stripe or Razorpay.** Checkout and webhook
  handling follow the providers' documented APIs and are tested with signed sample events; try
  them in each provider's test mode before charging anyone ([docs/SAAS_BILLING.md](docs/SAAS_BILLING.md)).
- **Exchange rates are entered by hand.** There is no rate feed yet.
- **The GST table covers a few HSN headings only**; check rates with your accountant before
  relying on generated purchase orders.
- **Accounts are email and password only.** No Google or Microsoft sign-in and no two-factor
  authentication yet.
- **One Fleetbase account for every organization**, and the arrival-forecast model is shared
  (see [docs/MULTI_TENANCY.md](docs/MULTI_TENANCY.md)).
