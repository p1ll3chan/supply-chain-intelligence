"""Prometheus metrics, served at /metrics (optionally behind METRICS_TOKEN)."""
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

REGISTRY = CollectorRegistry(auto_describe=True)

HTTP_REQUESTS = Counter(
    "sci_http_requests_total", "HTTP requests handled", ["method", "route", "status"], registry=REGISTRY)
HTTP_LATENCY = Histogram(
    "sci_http_request_duration_seconds", "HTTP request duration", ["method", "route"], registry=REGISTRY,
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30))
JOBS_FINISHED = Counter(
    "sci_jobs_finished_total", "Background jobs finished, by outcome (done, queued = retry, dead)",
    ["kind", "status"], registry=REGISTRY)
JOBS_BY_STATUS = Gauge(
    "sci_jobs", "Background jobs currently in each status", ["status"], registry=REGISTRY)
WORKERS_ALIVE = Gauge(
    "sci_workers_alive", "Workers that reported a heartbeat in the last two minutes", registry=REGISTRY)


def render(db) -> bytes:
    """Refresh the gauges that are read from the database, then render everything."""
    from datetime import timedelta
    from app.auth.tokens import utcnow
    from app.jobs import queue_depth
    from app.models.tenancy import WorkerHeartbeat
    try:
        depth = queue_depth(db)
        for status in ("queued", "running", "done", "dead"):
            JOBS_BY_STATUS.labels(status=status).set(depth.get(status, 0))
        WORKERS_ALIVE.set(db.query(WorkerHeartbeat)
                          .filter(WorkerHeartbeat.last_seen_at > utcnow() - timedelta(minutes=2)).count())
    except Exception:   # a database hiccup must not hide the HTTP metrics
        pass
    return generate_latest(REGISTRY)
