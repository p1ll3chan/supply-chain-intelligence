"""
Fixed-window rate limiter for authentication endpoints.

In-process memory: correct for one API process. With several instances, swap in the Redis
implementation (Phase 5) behind the same `hit` interface; per-account lockout is stored in the
database and already works across instances.
"""
import threading
import time
from collections import defaultdict

from fastapi import HTTPException, Request, status


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_seconds: int = 60) -> bool:
        """Record one attempt; False when the key is over its limit."""
        now = time.monotonic()
        with self._lock:
            recent = [t for t in self._hits[key] if now - t < window_seconds]
            recent.append(now)
            self._hits[key] = recent
            return len(recent) <= limit

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def client_ip(request: Request) -> str:
    # Behind a reverse proxy, uvicorn's --proxy-headers sets request.client from X-Forwarded-For
    # for trusted proxies only; the header itself is never trusted here.
    return request.client.host if request.client else "unknown"


def enforce(request: Request, bucket: str, limit: int) -> None:
    if not limiter.hit(f"{bucket}:{client_ip(request)}", limit):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again in a minute.")
