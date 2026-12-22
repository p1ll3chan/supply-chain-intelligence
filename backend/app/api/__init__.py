"""
API router — aggregates all route modules.
Each phase adds its routes here.
"""
from fastapi import APIRouter

from app.api.routes.health import router as health_router
from app.api.routes.components import router as components_router
from app.api.routes.suppliers import router as suppliers_router
from app.api.routes.rfqs import router as rfqs_router
from app.api.routes.scoring import router as scoring_router
from app.api.routes.rag import router as rag_router
from app.api.routes.purchase_orders import router as purchase_orders_router
from app.api.routes.ml import router as ml_router
from app.api.routes.supply_chain_events import router as supply_chain_events_router
from app.api.routes.inventory_risk import router as inventory_risk_router
from app.api.routes.sourcing import router as sourcing_router
from app.api.routes.buyers import router as buyers_router
from app.api.routes.paperwork import router as paperwork_router
from app.api.routes.agent import router as agent_router
from app.api.routes.tracking import router as tracking_router
from app.api.routes.fleetbase import router as fleetbase_router
from app.api.routes.auth import router as auth_router
from app.api.routes.organizations import router as organizations_router

api_router = APIRouter()

# Phase 0 — Health
api_router.include_router(health_router)

# Phase 1 — Components
api_router.include_router(components_router)

# Phase 2 — Suppliers
api_router.include_router(suppliers_router)

# Phase 3 — RFQs
api_router.include_router(rfqs_router)

# Phase 5 — Scoring
api_router.include_router(scoring_router)

# Phase 6 — RAG Intelligence
api_router.include_router(rag_router)

# Phase 7 — Purchase Orders
api_router.include_router(purchase_orders_router)

# Phase 8 — Machine Learning
api_router.include_router(ml_router)

# Phase 9 — Supply Chain Events
api_router.include_router(supply_chain_events_router)

# Phase 10 — Inventory Risk
api_router.include_router(inventory_risk_router)

# Platform — multi-industry sourcing, buyer-perspective ranking, AI agent, live tracking
api_router.include_router(sourcing_router)
api_router.include_router(buyers_router)
api_router.include_router(paperwork_router)
api_router.include_router(agent_router)
api_router.include_router(tracking_router)

# Integrations — Fleetbase delivery execution and tracking webhooks
api_router.include_router(fleetbase_router)

# SaaS — accounts, sessions, organizations, members
api_router.include_router(auth_router)
api_router.include_router(organizations_router)
