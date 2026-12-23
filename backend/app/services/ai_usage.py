"""AI execution log (ai_usage_events) and the per-organization usage summary."""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.tenancy import AIUsageEvent
from app.tenancy import get_tenant, set_tenant

logger = logging.getLogger(__name__)


@contextmanager
def logged(db: Session, feature: str, provider_obj, user_id: Optional[int], offline: bool = False):
    """Time an AI request and log it, whatever the outcome. The log row is committed on its own,
    so a failed request is still recorded."""
    start = time.monotonic()
    status = "offline" if offline else "ok"
    # providers may be shared between requests: log the tokens this request added
    before_in = getattr(provider_obj, "tokens_in", 0) or 0
    before_out = getattr(provider_obj, "tokens_out", 0) or 0
    try:
        yield
    except Exception:
        status = "error"
        raise
    finally:
        _write(db, AIUsageEvent(
            user_id=user_id, feature=feature, status=status,
            provider=None if offline else "openrouter",
            model=getattr(provider_obj, "model", None) or getattr(provider_obj, "model_label", None),
            latency_ms=int((time.monotonic() - start) * 1000),
            input_tokens=_delta(provider_obj, "tokens_in", before_in),
            output_tokens=_delta(provider_obj, "tokens_out", before_out)))


def _write(db: Session, row: AIUsageEvent) -> None:
    """Commit the log row in its own session: the request's session may hold a failed
    transaction, and rolling that back would detach objects the request still uses."""
    log = Session(bind=db.get_bind())
    try:
        set_tenant(log, get_tenant(db))
        log.add(row)
        log.commit()
    except Exception:                       # the log must never break the request
        log.rollback()
        logger.exception("could not record AI usage")
    finally:
        log.close()


def _delta(obj, attr: str, before: int) -> Optional[int]:
    after = getattr(obj, attr, None)
    return None if after is None else after - before


def summary(db: Session, days: int = 30) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = (db.query(AIUsageEvent.feature, AIUsageEvent.status, func.count(AIUsageEvent.id),
                     func.coalesce(func.sum(AIUsageEvent.input_tokens), 0),
                     func.coalesce(func.sum(AIUsageEvent.output_tokens), 0),
                     func.avg(AIUsageEvent.latency_ms))
            .filter(AIUsageEvent.created_at >= since)
            .group_by(AIUsageEvent.feature, AIUsageEvent.status).all())
    return {"days": days, "by_feature": [
        {"feature": f, "status": s, "requests": n, "input_tokens": int(ti), "output_tokens": int(to),
         "avg_latency_ms": round(float(lat)) if lat is not None else None} for f, s, n, ti, to, lat in rows]}
