"""
Supply Chain Intelligence System — FastAPI Application Entry Point.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.api import api_router
from app.database.session import Base, engine
from app.database.schema_sync import add_missing_columns
from app.database import migrate
from app.services import fleetbase_autosync

# Ensure all models are registered
import app.models.supply_chain_event  # noqa: F401
import app.models.inventory  # noqa: F401
import app.models.buyer  # noqa: F401
import app.models.procurement_document  # noqa: F401
import app.models.shipment  # noqa: F401
import app.models  # noqa: F401  registers every model, including tenancy

settings = get_settings()

app = FastAPI(
    title="Supply Chain Intelligence System",
    version="0.1.0",
    description="End-to-end Supply Chain Intelligence System API",
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS — allow frontend dev server
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173", "http://frontend:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount all API routes
app.include_router(api_router, prefix="/api/v1")


@app.on_event("startup")
def on_startup():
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
    # Poll active Fleetbase deliveries (no-op unless Fleetbase is configured)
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
