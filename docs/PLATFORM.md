# Procurement Platform: Architecture and Roadmap

## The product

A procurement co-pilot for Indian manufacturers in any industry (textiles, metals, plastics,
packaging, food processing, automotive, electronics...). A business that needs supplies to build
products at scale uses it to:

1. **Find suppliers** across Indian sources, deduplicated into one verified catalog
2. **Choose the right ones from its own perspective**: priorities, location, certifications, and its
   requirements in plain words, backed by evidence from supplier documents (RAG)
3. **Let an AI agent do the paperwork and communication**: RFQ letters, NDAs, supply agreements,
   purchase orders, supplier emails, all as drafts a person approves
4. **Watch deliveries live**: GPS pings → ETA, arrival, stall detection
5. **Know early when a delivery is in trouble and what to do**: ML prediction + live ETA + stock
   position → ranked recovery options with time recovered, cost and effort

## Flow

```
 BOM / materials (Excel, any industry, HSN codes)
        │
        ▼
 Sourcing ──► IndiaMART / TradeIndia / GeM exports, Udyam (data.gov.in), vendor master
        │      dedupe: GSTIN → Udyam no. → normalised name + state
        ▼
 Buyer profile (priorities, delivery point, certs, MSME preference, free-text needs)
        │
        ▼
 Recommendation: constraints → 6 normalised metrics × buyer weights → RAG evidence & risk flags
        │
        ▼
 AI agent: create RFQs + RFQ letters ─► DRAFT messages ─► human approves ─► send
        │   quotes come back ─► scoring ─► PO
        │   NDA / supply agreement / PO document (Indian clauses, review notice)
        ▼
 Shipment + live pings ─► ETA, arrival, stall ─► TRANSIT_DELAY event ─► ML re-prediction
        │
        ▼
 Disruption engine ─► severity + ranked options ─► agent drafts escalation to supplier
```

## Data sources: what is actually possible

| Source | What you get | How the platform uses it | Limits |
|---|---|---|---|
| IndiaMART | Companies, product listings, listed prices, MOQ, city | Import CSV/XLSX you export or compile from your account (`source=indiamart`) | No public buyer-search API; scraping breaks their terms. Listings ≠ live stock |
| TradeIndia | Supplier profiles, categories, contact details | Import (`source=tradeindia`) | Same as above |
| GeM | Registered sellers, catalogue, prices | Import (`source=gem`) | Marketplace listings ≠ warehouse stock |
| Udyam / MSME | Registered MSMEs, state, district, activity (NIC) | `DataGovUdyamProvider` via data.gov.in API, or import (`source=udyam`) | Company-level only, no products/prices. Set `DATA_GOV_IN_UDYAM_RESOURCE_ID` to the dataset you use |
| Your vendor master | Anything | Import (`source=manual`) | |

Column names are matched flexibly (`Company Name`, `Seller Name`, `Name of Enterprise`... all map to
`supplier_name`). See `backend/app/services/sourcing/importers.py`.

**Stock availability** is the gap no public source fills. The way to close it is in the RFQ: the
letter asks for capacity and lead time, and the quotation is the authoritative answer. Recommendations
label listing-based numbers as "estimated (request a quote to confirm)".

## API (all under `/api/v1`)

| Area | Endpoints |
|---|---|
| Sourcing | `POST /sourcing/import` (multipart: `source`, `file`) · `POST /sourcing/components/{id}/discover?state=` · `GET /sourcing/suppliers?q=&state=&industry=&verified=` · `GET /sourcing/suppliers/{id}` |
| Buyer & ranking | `POST/GET /buyers` · `GET/PATCH /buyers/{id}` · `GET /components/{id}/recommendations?buyer_profile_id=&query=` |
| Paperwork | `POST /paperwork` (`RFQ_LETTER`, `NDA`, `SUPPLY_AGREEMENT`, `PURCHASE_ORDER`) · `GET /paperwork` · `GET /paperwork/{id}` · `PATCH /paperwork/{id}/status` |
| Messages | `GET /messages` · `POST /messages/inbound` · `POST /messages/{id}/approve` · `POST /messages/{id}/send` |
| Agent | `POST /agent/runs` `{goal, context}` · `GET /agent/runs` · `GET /agent/runs/{id}` |
| Tracking | `POST /purchase-orders/{id}/shipment` · `POST /shipments/{id}/pings` · `GET /purchase-orders/{id}/tracking` |
| Disruption | `GET /purchase-orders/{id}/disruption` |

## Safety rules built in

- The agent only creates drafts. Messages must be **approved by a person** before `send` works.
- Generated legal documents carry a review notice; MSME payment terms are capped at 45 days
  (MSMED Act s.15) and only claim Udyam registration when a number is on file.
- Agent runs keep every tool call and result (`AgentRun.steps`) for audit.
- One failing sourcing provider never blocks the others; errors are returned, not hidden.
- Tests force mock AI providers, so they never call paid APIs.

## Roadmap

**Done in this phase (backend, 41 new tests)**
- Industry-agnostic materials, India supplier identity (GSTIN, Udyam, geo), multi-source sourcing
- Buyer-perspective recommendation with RAG evidence and explanations
- Agent (LLM tool-calling + rule-based playbooks), paperwork, human-approved messaging
- Live tracking with stall → ML re-prediction; disruption decision engine

**Next**
1. **Dashboard**: sourcing import, buyer profile editor, recommendation view with evidence,
   agent console + approval queue, live map (Leaflet + OpenStreetMap), disruption panel
2. **Database migrations** (Alembic): the app still uses `create_all`, which does not add new columns
   to existing tables. Until then, delete `backend/dev.db` (or the Postgres volume) to pick up the new schema
3. **Real delivery channels**: SMTP/Gmail and WhatsApp Business senders behind `MessageSender`;
   inbound webhook parsing quotes into `SupplierQuotation`
4. **Auth & multi-tenancy**: organisations, users, roles (approver vs buyer), per-tenant API keys
5. **ML on real outcomes**: retrain arrival models from delivered POs + shipments instead of synthetic data;
   add distance, mode and lane features; industry-agnostic category encoding
6. **Vector store**: move embeddings from JSON columns to pgvector
7. **Carrier/GPS integrations**: FASTag / e-way bill / carrier APIs feeding `/pings`
8. **E-signature** for agreements and **GST/e-invoice** checks on suppliers
