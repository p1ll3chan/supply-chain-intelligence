"""
Supply Chain Intelligence System — FastAPI Application Entry Point.
"""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.api import api_router
from app.database.session import Base, engine
from app.database.schema_sync import add_missing_columns
from app.core import deployment
from app.database import migrate
from app.services import fleetbase_autosync
from app.observability.logs import configure_logging
from app.observability.middleware import RequestContextMiddleware
import app.jobs.handlers  # noqa: F401  so the API can enqueue every job kind

# Ensure all models are registered
import app.models.supply_chain_event  # noqa: F401
import app.models.inventory  # noqa: F401
import app.models.buyer  # noqa: F401
import app.models.procurement_document  # noqa: F401
import app.models.shipment  # noqa: F401
import app.models  # noqa: F401  registers every model, including tenancy

settings = get_settings()
configure_logging()

app = FastAPI(
    title="Supply Chain Intelligence System",
    version="0.1.0",
    description="End-to-end Supply Chain Intelligence System API",
    docs_url="/docs",
    redoc_url="/redoc",
)


from app.billing import PlanLimitReached  # noqa: E402


@app.exception_handler(PlanLimitReached)
async def _plan_limit(request: Request, exc: PlanLimitReached):
    """402: the plan doesn't include this, or its allowance is used up. The body says which."""
    return JSONResponse(status_code=402, content=exc.to_dict())

# CORS for a web app served from another origin (the dev server); production serves both
# from one origin through nginx
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)
app.add_middleware(RequestContextMiddleware)

# Mount all API routes
app.include_router(api_router, prefix="/api/v1")


@app.on_event("startup")
def on_startup():
    deployment.check(settings)
    env = settings.APP_ENV.lower()
    if env == "testing":
        Base.metadata.create_all(bind=engine)  # tests build their own schema
    elif env == "development":
        migrate.upgrade_to_head(engine)
        add_missing_columns(engine, Base.metadata)  # dev safety net; migrations are the source of truth
    else:
        migrate.require_head(engine)


_background_tasks = []


@app.on_event("startup")
async def start_background_tasks():
    # Normally the worker (`python -m app.worker`) polls Fleetbase. Single-process setups
    # without a worker can poll from the API instead with RUN_SCHEDULER_IN_API=true.
    if not settings.RUN_SCHEDULER_IN_API:
        return
    task = fleetbase_autosync.start()
    if task is not None:
        _background_tasks.append(task)


@app.on_event("shutdown")
async def stop_background_tasks():
    for task in _background_tasks:
        task.cancel()


@app.get("/", tags=["Root"])
def root() -> dict:
    """Root endpoint — confirms the service is running."""
    return {
        "service": "Supply Chain Intelligence System",
        "version": "0.1.0",
        "docs": "/docs",
    }
