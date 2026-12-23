"""
Background jobs stored in the main database and run by the worker (`python -m app.worker`).

Why the database and not Redis: a job is inserted in the same transaction as the change that
needs it, so it exists exactly when that change is committed (no lost jobs, no jobs for
rolled-back work), and small deployments need nothing extra.

Guarantees:
- A job is claimed by one worker at a time (compare-and-set on status; a lease expires if the
  worker dies, and the job is retried).
- Each job runs inside its organization (tenant_scope), or system_scope for platform jobs.
- At least once: a job can run again after a crash, so handlers must be safe to repeat.
- Failures retry with exponential backoff; after max_attempts the job is "dead" and kept for
  inspection.
"""
import logging
import random
import traceback
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import and_, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.tokens import as_utc, utcnow
from app.core.config import get_settings
from app.models.tenancy import BackgroundJob
from app.tenancy import get_tenant, system_scope, tenant_scope

logger = logging.getLogger(__name__)

Handler = Callable[[Session, Dict[str, Any]], Any]
HANDLERS: Dict[str, Handler] = {}

_CURRENT = object()   # sentinel: "the session's current organization"


def job(kind: str) -> Callable[[Handler], Handler]:
    """Register a handler: `@job("email.send") def send(db, payload): ...`"""
    def register(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn
    return register


def enqueue(db: Session, kind: str, payload: Optional[Dict[str, Any]] = None, *,
            organization_id: Any = _CURRENT, run_at: Optional[datetime] = None,
            idempotency_key: Optional[str] = None, max_attempts: Optional[int] = None) -> BackgroundJob:
    """Add a job to this transaction. It becomes visible to workers when the caller commits.

    By default the job runs as the session's current organization; pass organization_id=None
    for a platform job. With idempotency_key, a second enqueue returns the existing job.
    """
    if kind not in HANDLERS:
        raise ValueError(f"Unknown job kind {kind!r}")
    org = get_tenant(db) if organization_id is _CURRENT else organization_id
    if idempotency_key:
        existing = db.query(BackgroundJob).filter(BackgroundJob.idempotency_key == idempotency_key).first()
        if existing is not None:
            return existing
    row = BackgroundJob(kind=kind, payload=payload or {}, organization_id=org, status="queued",
                        run_at=run_at or utcnow(), idempotency_key=idempotency_key, attempts=0,
                        max_attempts=max_attempts or get_settings().JOB_MAX_ATTEMPTS)
    db.add(row)
    return row


def enqueue_once(db: Session, kind: str, idempotency_key: str, **kwargs) -> bool:
    """Commit a job unless one with this key exists (safe when several workers race). True if added."""
    if db.query(BackgroundJob.id).filter(BackgroundJob.idempotency_key == idempotency_key).first():
        return False
    try:
        enqueue(db, kind, idempotency_key=idempotency_key, **kwargs)
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False


def backoff_seconds(attempts: int) -> float:
    """10s, 20s, 40s ... capped at one hour, with jitter so retries do not stampede."""
    base = min(3600.0, 10.0 * (2 ** max(0, attempts - 1)))
    return base * random.uniform(0.8, 1.2)


def claim(db: Session, worker_id: str, limit: int = 10) -> List[BackgroundJob]:
    """Claim up to `limit` due jobs for this worker; each claim is an atomic compare-and-set."""
    now = utcnow()
    lease = timedelta(seconds=get_settings().JOB_LEASE_SECONDS)
    due = or_(
        and_(BackgroundJob.status == "queued", BackgroundJob.run_at <= now),
        and_(BackgroundJob.status == "running", BackgroundJob.locked_until < now),   # worker died
    )
    candidates = (db.query(BackgroundJob.id, BackgroundJob.status, BackgroundJob.attempts)
                  .filter(due).order_by(BackgroundJob.run_at, BackgroundJob.id).limit(limit).all())
    claimed = []
    for job_id, status, attempts in candidates:
        result = db.execute(
            update(BackgroundJob)
            .where(BackgroundJob.id == job_id, BackgroundJob.status == status,
                   BackgroundJob.attempts == attempts)
            .values(status="running", locked_by=worker_id, locked_until=now + lease, attempts=attempts + 1)
            .execution_options(synchronize_session=False))
        db.commit()
        if result.rowcount == 1:
            claimed.append(job_id)
    return [db.get(BackgroundJob, i) for i in claimed]


def run_job(db: Session, row: BackgroundJob) -> bool:
    """Run one claimed job. True if it succeeded."""
    job_id, kind, org, payload = row.id, row.kind, row.organization_id, dict(row.payload or {})
    handler = HANDLERS.get(kind)
    try:
        if handler is None:
            raise RuntimeError(f"No handler registered for {kind!r}")
        scope = tenant_scope(db, org) if org is not None else system_scope(db)
        with scope:
            handler(db, payload)
            db.commit()
    except Exception as e:
        db.rollback()
        row = db.get(BackgroundJob, job_id)
        row.last_error = "".join(traceback.format_exception_only(type(e), e)).strip()[:2000]
        row.locked_by = row.locked_until = None
        if row.attempts >= row.max_attempts:
            row.status, row.finished_at = "dead", utcnow()
            logger.error("job %s %s dead after %s attempts: %s", job_id, kind, row.attempts, row.last_error)
        else:
            row.status, row.run_at = "queued", utcnow() + timedelta(seconds=backoff_seconds(row.attempts))
            logger.warning("job %s %s failed (attempt %s), retrying at %s: %s",
                           job_id, kind, row.attempts, row.run_at, row.last_error)
        db.commit()
        _record_metric(kind, row.status)
        return False
    row = db.get(BackgroundJob, job_id)
    row.status, row.finished_at, row.locked_by, row.locked_until, row.last_error = "done", utcnow(), None, None, None
    db.commit()
    _record_metric(kind, "done")
    return True


def run_pending(db: Session, worker_id: str, max_jobs: Optional[int] = None) -> int:
    """Claim and run due jobs until none are left (or max_jobs). Returns how many ran."""
    ran = 0
    while max_jobs is None or ran < max_jobs:
        batch = claim(db, worker_id, limit=min(10, (max_jobs - ran) if max_jobs else 10))
        if not batch:
            break
        for row in batch:
            run_job(db, row)
            ran += 1
    return ran


def queue_depth(db: Session) -> Dict[str, int]:
    """Jobs by status, for metrics and readiness."""
    from sqlalchemy import func
    return dict(db.query(BackgroundJob.status, func.count()).group_by(BackgroundJob.status).all())


def is_overdue(row: BackgroundJob, now: Optional[datetime] = None) -> bool:
    return row.status == "queued" and as_utc(row.run_at) < (now or utcnow()) - timedelta(minutes=5)


def _record_metric(kind: str, status: str) -> None:
    try:
        from app.observability.metrics import JOBS_FINISHED
        JOBS_FINISHED.labels(kind=kind, status=status).inc()
    except Exception:   # metrics must never break job processing
        pass
