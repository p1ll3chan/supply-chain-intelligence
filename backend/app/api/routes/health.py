"""
Health check API routes.
Provides liveness and readiness endpoints.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import text
from pydantic import BaseModel
from typing import Literal

from app.database.session import get_db
from app.core.config import get_settings

router = APIRouter()
settings = get_settings()


class HealthResponse(BaseModel):
    status: Literal["healthy", "degraded"]

@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Health Check",
    tags=["Health"],
)
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    """
    Liveness + readiness check.
    """
    try:
        db.execute(text("SELECT 1"))
        return HealthResponse(status="healthy")
    except Exception:
        return HealthResponse(status="degraded")
