"""Per-request id, access log line and HTTP metrics."""
import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.observability.logs import org_id_var, request_id_var, user_id_var
from app.observability.metrics import HTTP_LATENCY, HTTP_REQUESTS

logger = logging.getLogger("app.access")
_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
REQUEST_ID_HEADER = "X-Request-ID"


def _route(request: Request) -> str:
    """The route template (/purchase-orders/{po_id}), so metrics do not explode per id."""
    route = request.scope.get("route")
    return getattr(route, "path", None) or "unmatched"


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        rid = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        tokens = (request_id_var.set(rid), org_id_var.set(None), user_id_var.set(None))
        request.state.request_id = rid
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers[REQUEST_ID_HEADER] = rid
            return response
        finally:
            elapsed = time.perf_counter() - start
            route = _route(request)
            if route != "/metrics":
                HTTP_REQUESTS.labels(request.method, route, str(status)).inc()
                HTTP_LATENCY.labels(request.method, route).observe(elapsed)
            org = getattr(request.state, "org", None)
            logger.info("%s %s %s %.1fms", request.method, request.url.path, status, elapsed * 1000, extra={
                "method": request.method, "path": request.url.path, "status": status,
                "duration_ms": round(elapsed * 1000, 1),
                # the request context vars are reset below; carry the ids on this record
                "organization_id": getattr(org, "organization", None) and org.organization.id,
                "user_id": getattr(org, "user", None) and org.user.id,
            })
            for var, tok in zip((request_id_var, org_id_var, user_id_var), tokens):
                var.reset(tok)
