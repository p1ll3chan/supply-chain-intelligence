"""
Logging setup. LOG_FORMAT=json writes one JSON object per line (for Loki, CloudWatch, Datadog,
Elastic...); every line carries the request id and, once known, the organization and user.
"""
import contextvars
import json
import logging
import sys
from datetime import datetime, timezone

from app.core.config import get_settings

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
org_id_var: contextvars.ContextVar[int | None] = contextvars.ContextVar("organization_id", default=None)
user_id_var: contextvars.ContextVar[int | None] = contextvars.ContextVar("user_id", default=None)


class ContextFilter(logging.Filter):
    """Copy the request context onto every record."""
    def filter(self, record: logging.LogRecord) -> bool:
        for name, var in (("request_id", request_id_var), ("organization_id", org_id_var), ("user_id", user_id_var)):
            if getattr(record, name, None) is None:   # values passed with extra= win
                setattr(record, name, var.get())
        return True


class JsonFormatter(logging.Formatter):
    FIELDS = ("request_id", "organization_id", "user_id", "method", "path", "status", "duration_ms")

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        for f in self.FIELDS:
            v = getattr(record, f, None)
            if v is not None:
                out[f] = v
        if record.exc_info:
            out["exception"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        rid = getattr(record, "request_id", None)
        return f"{line} [req={rid}]" if rid else line


_configured = False


def configure_logging() -> None:
    """Install one stream handler on the root logger (idempotent)."""
    global _configured
    if _configured:
        return
    settings = get_settings()
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(ContextFilter())
    handler.setFormatter(JsonFormatter() if settings.LOG_FORMAT.lower() == "json"
                         else TextFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers = [h for h in root.handlers if getattr(h, "_sci", False)]
    handler._sci = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(settings.LOG_LEVEL.upper())
    _configured = True
