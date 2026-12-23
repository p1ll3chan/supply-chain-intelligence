"""
API router — aggregates all route modules.
Each phase adds its routes here.
"""
from fastapi import APIRouter, Depends

from app.tenancy.guard import tenant_guard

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
from app.api.routes.files import router as files_router
from app.api.routes.notifications import router as notifications_router
from app.api.routes.exchange_rates import router as exchange_rates_router
from app.api.routes.billing import router as billing_router
from app.api.routes.auth import router as auth_router
from app.api.routes.organizations import router as organizations_router

api_router = APIRouter()

# Business data lives inside an organization: every route below passes tenant_guard, which
# signs the caller in, checks their membership and role, and scopes the database session.
TENANT = [Depends(tenant_guard)]

# Phase 0 — Health
api_router.include_router(health_router)

# Phase 1 — Components
api_router.include_router(components_router, dependencies=TENANT)
api_router.include_router(files_router, dependencies=TENANT)
api_router.include_router(notifications_router, dependencies=TENANT)
api_router.include_router(exchange_rates_router, dependencies=TENANT)
api_router.include_router(billing_router, dependencies=TENANT)

# Phase 2 — Suppliers
api_router.include_router(suppliers_router, dependencies=TENANT)

# Phase 3 — RFQs
api_router.include_router(rfqs_router, dependencies=TENANT)

# Phase 5 — Scoring
api_router.include_router(scoring_router, dependencies=TENANT)

# Phase 6 — RAG Intelligence
api_router.include_router(rag_router, dependencies=TENANT)

# Phase 7 — Purchase Orders
api_router.include_router(purchase_orders_router, dependencies=TENANT)

# Phase 8 — Machine Learning
api_router.include_router(ml_router, dependencies=TENANT)

# Phase 9 — Supply Chain Events
api_router.include_router(supply_chain_events_router, dependencies=TENANT)

# Phase 10 — Inventory Risk
api_router.include_router(inventory_risk_router, dependencies=TENANT)

# Platform — multi-industry sourcing, buyer-perspective ranking, AI agent, live tracking
api_router.include_router(sourcing_router, dependencies=TENANT)
api_router.include_router(buyers_router, dependencies=TENANT)
api_router.include_router(paperwork_router, dependencies=TENANT)
api_router.include_router(agent_router, dependencies=TENANT)
api_router.include_router(tracking_router, dependencies=TENANT)

# Integrations — Fleetbase delivery execution and tracking webhooks
api_router.include_router(fleetbase_router, dependencies=TENANT)

# SaaS — accounts, sessions, organizations, members
api_router.include_router(auth_router)
api_router.include_router(organizations_router)
