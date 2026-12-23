"""
Background worker: `python -m app.worker` (from backend/).

Runs queued jobs (app/jobs) and schedules periodic work. Run one or more next to the API;
they coordinate through the database, so adding workers adds capacity without double work.

  python -m app.worker            run until stopped (SIGTERM/SIGINT finish the current job)
  python -m app.worker --burst    run what is due now, then exit (cron, tests, one-off catch-up)
"""
import argparse
import logging
import os
import signal
import socket
import time
import uuid
from datetime import timedelta

import app.models  # noqa: F401  registers every model
import app.jobs.handlers  # noqa: F401  registers job handlers
from app.auth.tokens import utcnow
from app.core.config import get_settings
from app.database.session import SessionLocal
from app.jobs import enqueue_once, run_pending
from app.models.tenancy import WorkerHeartbeat
from app.observability.logs import configure_logging

logger = logging.getLogger("app.worker")

_stop = False


def _request_stop(signum, frame):  # noqa: ARG001
    global _stop
    _stop = True
    logger.info("stop requested (signal %s); finishing the current job", signum)


def heartbeat(db, worker_id: str, jobs_done: int) -> None:
    row = db.get(WorkerHeartbeat, worker_id)
    if row is None:
        row = WorkerHeartbeat(worker_id=worker_id, hostname=socket.gethostname(), started_at=utcnow())
        db.add(row)
    row.last_seen_at, row.jobs_done = utcnow(), jobs_done
    db.commit()


def schedule_periodic(db) -> None:
    """Queue periodic platform jobs once per time slot, however many workers are running."""
    every = get_settings().FLEETBASE_SYNC_SECONDS
    if every > 0:
        slot = int(time.time() // every)
        enqueue_once(db, "fleetbase.sync_open", f"fleetbase.sync_open:{every}:{slot}",
                     organization_id=None, max_attempts=1)


def cleanup(db, older_than_days: int = 7) -> int:
    """Delete finished jobs after a week (dead jobs are kept for inspection)."""
    from app.models.tenancy import BackgroundJob
    cutoff = utcnow() - timedelta(days=older_than_days)
    n = (db.query(BackgroundJob).filter(BackgroundJob.status == "done", BackgroundJob.finished_at < cutoff)
         .delete(synchronize_session=False))
    db.commit()
    return n


def work(burst: bool = False, worker_id: str | None = None) -> int:
    settings = get_settings()
    worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
    db = SessionLocal()
    done = 0
    last_cleanup = 0.0
    logger.info("worker %s started (poll every %ss)", worker_id, settings.WORKER_POLL_SECONDS)
    try:
        while not _stop:
            heartbeat(db, worker_id, done)
            schedule_periodic(db)
            done += run_pending(db, worker_id)
            if time.time() - last_cleanup > 3600:
                cleanup(db)
                last_cleanup = time.time()
            if burst:
                break
            time.sleep(settings.WORKER_POLL_SECONDS)
    finally:
        try:
            heartbeat(db, worker_id, done)     # final count, so the table matches the log
        except Exception:                      # shutting down; never mask the real error
            db.rollback()
        db.close()
        logger.info("worker %s stopped after %s jobs", worker_id, done)
    return done


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--burst", action="store_true", help="run due jobs once, then exit")
    args = parser.parse_args()
    configure_logging()
    from app.core import deployment
    deployment.check(get_settings())
    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)
    work(burst=args.burst)


if __name__ == "__main__":
    main()
