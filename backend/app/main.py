"""
Supply Chain Intelligence System — FastAPI Application Entry Point.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.api import api_router
from app.database.session import Base, engine
from app.database.schema_sync import add_missing_columns

# Ensure all models are registered
import app.models.supply_chain_event  # noqa: F401
import app.models.inventory  # noqa: F401
import app.models.buyer  # noqa: F401
import app.models.procurement_document  # noqa: F401
import app.models.shipment  # noqa: F401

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
    Base.metadata.create_all(bind=engine)
    add_missing_columns(engine, Base.metadata)


@app.get("/", tags=["Root"])
def root() -> dict:
    """Root endpoint — confirms the service is running."""
    return {
        "service": "Supply Chain Intelligence System",
        "version": "0.1.0",
        "docs": "/docs",
    }
