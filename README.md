# Supply Chain Intelligence System

A full-stack supply chain management platform with ML-powered arrival prediction, RAG-based supplier intelligence, and real-time risk analysis.

## System Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                      Frontend (React)                        │
│  Vite + TypeScript + Vitest                                  │
│  Tab-based dashboard: Components, Suppliers, POs,           │
│  Arrival Prediction, Inventory Risk                          │
│  Proxies /api → localhost:8000                               │
└─────────────────────────┬───────────────────────────────────┘
                          │ HTTP
┌─────────────────────────▼───────────────────────────────────┐
│                    Backend (FastAPI)                          │
│  10 route modules · 30+ endpoints · SQLAlchemy ORM           │
├──────────┬──────────┬──────────┬──────────┬─────────────────┤
│ Components│ Suppliers│   RFQs   │   POs    │  Supply Chain   │
│ Import    │ Discover │ Create   │ Create   │  Events         │
│           │ Score    │ Send     │ Status   │  Predictions    │
│           │ Rank     │ Quote    │          │  Inventory Risk │
├──────────┴──────────┴──────────┴──────────┴─────────────────┤
│  ML Engine (scikit-learn)  │  RAG Engine (vector search)    │
│  Synthetic data training   │  Mock embeddings + LLM         │
│  Regression + Classification│  Document chunking + retrieval │
├────────────────────────────┴────────────────────────────────┤
│              SQLite (tests) / PostgreSQL (production)         │
└─────────────────────────────────────────────────────────────┘
```

## Setup

### Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Run server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Run tests
python -m pytest
```

### Frontend

```bash
cd frontend
npm install

# Run dev server (proxies /api to backend)
npm run dev

# Run tests
npx vitest run
```

### Docker

```bash
docker-compose up --build
```

## API Documentation

All endpoints are prefixed with `/api/v1`. Interactive docs at `http://localhost:8000/docs`.

### Components
| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/components/import` | Import components from Excel (.xlsx/.xls) |
| `GET` | `/components` | List all components |
| `GET` | `/components/{id}` | Get component by ID |

### Supplier Discovery & Scoring
| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/components/{id}/discover-suppliers` | Discover suppliers for a component |
| `GET` | `/components/{id}/suppliers` | List linked suppliers |
| `POST` | `/components/{id}/score-suppliers` | Score suppliers with custom weights |
| `GET` | `/components/{id}/supplier-ranking` | Get ranked supplier list |

### RFQs
| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/rfqs` | Create RFQ (DRAFT status) |
| `POST` | `/rfqs/{id}/send` | Send RFQ via automation adapter |
| `POST` | `/rfqs/{id}/response` | Submit supplier quotation |

### Purchase Orders
| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/purchase-orders` | Create purchase order |
| `GET` | `/purchase-orders` | List all POs |
| `GET` | `/purchase-orders/{id}` | Get PO by ID |
| `PATCH` | `/purchase-orders/{id}/status` | Update PO status |

**Status transitions:** DRAFT → APPROVED → PLACED → IN_PROGRESS → DELIVERED (or CANCELLED from any active state)

### Machine Learning
| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/ml/train` | Train models on synthetic data |
| `GET` | `/ml/purchase-orders/{id}/prediction` | Get arrival prediction |

### Supply Chain Events
| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/purchase-orders/{id}/events` | Create event (triggers prediction update) |
| `GET` | `/purchase-orders/{id}/events` | List events for a PO |
| `GET` | `/purchase-orders/{id}/prediction-history` | Prediction history |

**Event types:** `PRODUCTION_PROGRESS_UPDATED`, `SUPPLIER_DELAY`, `QUALITY_FAILURE`, `SHIPMENT_DISPATCHED`, `TRANSIT_DELAY`, `WAREHOUSE_DELAY`

### Inventory Risk
| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/purchase-orders/{id}/inventory-risk` | Get inventory risk analysis |

### RAG Intelligence
| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/suppliers/documents` | Ingest supplier document |
| `GET` | `/suppliers/{id}/documents` | List supplier documents |
| `POST` | `/suppliers/{id}/search` | Vector search across documents |
| `POST` | `/suppliers/{id}/query` | Full RAG intelligence report |

## ML Methodology

### Data
- All training data is **synthetic** and labeled `"SYNTHETIC DATA"` for transparency
- Generated with deterministic random seeds for reproducibility
- Features: order quantity, unit price, lead time, supplier reliability, quality score, category encoding

### Models
- **Regression:** Predicts `days_until_arrival` (RandomForest, Ridge, Lasso, ElasticNet — best selected by CV)
- **Classification:** Predicts `is_late` probability (RandomForest, LogisticRegression, GradientBoosting — best selected by CV)
- Models saved as `.pkl` files in `app/ml/saved_models/`

### Feature Engineering
- Numerical: quantity, price, lead time, reliability scores
- Categorical: component category one-hot encoded
- Temporal: order date features, required date gap

### Risk Level
- **LOW:** delay probability < 0.3
- **MEDIUM:** delay probability 0.3–0.7
- **HIGH:** delay probability > 0.7

## RAG Methodology

### Document Processing
1. Documents ingested with source type (news/review/pdf/feedback/other)
2. Text chunked into 500-character segments with 50-character overlap
3. Embeddings generated via `MockEmbeddingProvider` (deterministic MD5-based 8-dim vectors)

### Retrieval
- Cosine similarity search across document chunks
- Optional supplier filtering
- Configurable top-k (default 5)

### Generation
- Retrieved chunks combined with supplier quantitative data
- Prompt constructed for LLM with context
- `MockLLMProvider` returns structured report for testing
- Sources returned with each report

## Testing

### Test Counts
| Suite | Tests | Status |
|-------|-------|--------|
| Components | 6 | All pass |
| Suppliers | 5 | All pass |
| RFQs | 10 | All pass |
| Quotations | 16 | All pass |
| Scoring | 10 | All pass |
| RAG | 16 | All pass |
| Purchase Orders | 13 | All pass |
| ML | 17 | All pass |
| Supply Chain Events | 19 | All pass |
| Inventory Risk | 14 | All pass |
| E2E Workflow | 12 | All pass |
| **Backend Total** | **144** | **All pass** |
| Frontend (Vitest) | 14 | All pass |
| **Grand Total** | **158** | **All pass** |

### Running Tests

```bash
# Backend (all tests)
cd backend && python -m pytest

# Backend (E2E only)
cd backend && python -m pytest tests/test_e2e_workflow.py -v

# Frontend
cd frontend && npx vitest run
```

### Test Infrastructure
- In-memory SQLite with `StaticPool` for test isolation
- `autouse` fixture clears all tables between tests
- Mock providers for all external dependencies (no real APIs called)
- ML models trained on synthetic data within test suite

## Known Limitations

- ML models trained on synthetic data — not production-ready
- Mock providers return deterministic responses — no real supplier data
- No authentication or authorization
- No WebSocket real-time updates
- Single-tenant design
