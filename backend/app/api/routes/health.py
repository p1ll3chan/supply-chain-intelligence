"""
Health and metrics endpoints (docs/OPERATIONS.md).

/health        backwards-compatible summary (database reachable)
/health/live   the process is up; never touches dependencies (restart only if this fails)
/health/ready  safe to receive traffic: database reachable, schema at the latest migration,
               Redis and object storage reachable when configured. 503 otherwise.
/metrics       Prometheus metrics (Bearer METRICS_TOKEN when set)
"""
import hmac
from datetime import timedelta
from typing import Dict, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.tokens import utcnow
from app.core.config import get_settings
from app.database.session import get_db

router = APIRouter()


class HealthResponse(BaseModel):
    status: Literal["healthy", "degraded"]


class ReadyResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: Dict[str, str]


@router.get("/health", response_model=HealthResponse, summary="Health Check", tags=["Health"])
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    try:
        db.execute(text("SELECT 1"))
        return HealthResponse(status="healthy")
    except Exception:
        return HealthResponse(status="degraded")


@router.get("/health/live", tags=["Health"])
def live() -> dict:
    return {"status": "alive"}


@router.get("/health/ready", response_model=ReadyResponse, tags=["Health"])
def ready(response: Response, db: Session = Depends(get_db)) -> ReadyResponse:
    settings = get_settings()
    checks: Dict[str, str] = {}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as e:
        checks["database"] = f"error: {type(e).__name__}"
    if checks["database"] == "ok" and settings.APP_ENV.lower() != "testing":
        from app.database import migrate
        try:
            current, head = migrate.current_revision(db.get_bind()), migrate.head_revision()
            checks["migrations"] = "ok" if current == head else f"behind: at {current}, latest is {head}"
        except Exception as e:
            checks["migrations"] = f"error: {type(e).__name__}"
    if settings.REDIS_URL:
        from app.core.redis_client import get_redis
        try:
            get_redis().ping()
            checks["redis"] = "ok"
        except Exception as e:
            checks["redis"] = f"error: {type(e).__name__}"
    try:
        from app.storage import get_storage
        get_storage().check()
        checks["storage"] = "ok"
    except Exception as e:
        checks["storage"] = f"error: {type(e).__name__}"
    # Informational: jobs still queue up without a worker, so this does not fail readiness
    if checks["database"] == "ok":
        from app.models.tenancy import WorkerHeartbeat
        alive = db.query(WorkerHeartbeat).filter(
            WorkerHeartbeat.last_seen_at > utcnow() - timedelta(minutes=2)).count()
        checks["workers"] = f"{alive} alive" if alive else "none (jobs will wait)"
    ok = all(v == "ok" for k, v in checks.items() if k != "workers")
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyResponse(status="ready" if ok else "not_ready", checks=checks)


@router.get("/metrics", include_in_schema=False)
def metrics(db: Session = Depends(get_db), authorization: str = Header(default="")) -> Response:
    token = get_settings().METRICS_TOKEN
    if token and not hmac.compare_digest(authorization, f"Bearer {token}"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Metrics token required.")
    from prometheus_client import CONTENT_TYPE_LATEST
    from app.observability.metrics import render
    return Response(render(db), media_type=CONTENT_TYPE_LATEST)
