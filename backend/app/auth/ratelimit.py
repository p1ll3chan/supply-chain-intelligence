"""
Rate limiter for authentication endpoints.

With REDIS_URL set, counts are shared by every API process (fixed one-minute windows in
Redis). Without it, an in-process sliding window: correct for a single API process.
Per-account lockout is stored in the database and works across processes either way.
If Redis is unreachable the limiter falls back to memory and logs a warning rather than
locking everyone out.
"""
import logging
import threading
import time
from collections import defaultdict

from fastapi import HTTPException, Request, status

from app.core.config import get_settings

logger = logging.getLogger(__name__)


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


class RedisRateLimiter:
    """Fixed window: one counter per key per window, expiring with the window."""
    def __init__(self, client, prefix: str = "sci:rl:") -> None:
        self.client = client
        self.prefix = prefix

    def hit(self, key: str, limit: int, window_seconds: int = 60) -> bool:
        window = int(time.time() // window_seconds)
        name = f"{self.prefix}{key}:{window}"
        pipe = self.client.pipeline()
        pipe.incr(name)
        pipe.expire(name, window_seconds + 5)
        count, _ = pipe.execute()
        return int(count) <= limit

    def reset(self) -> None:
        for name in self.client.scan_iter(f"{self.prefix}*"):
            self.client.delete(name)


class _Limiter:
    """Redis when configured, memory otherwise (and if Redis fails)."""
    def __init__(self) -> None:
        self.memory = RateLimiter()

    def _redis(self):
        if not get_settings().REDIS_URL:
            return None
        from app.core.redis_client import get_redis
        return RedisRateLimiter(get_redis())

    def hit(self, key: str, limit: int, window_seconds: int = 60) -> bool:
        backend = self._redis()
        if backend is not None:
            try:
                return backend.hit(key, limit, window_seconds)
            except Exception as e:
                logger.warning("Redis rate limiter unavailable (%s); using in-process limits", type(e).__name__)
        return self.memory.hit(key, limit, window_seconds)

    def reset(self) -> None:
        self.memory.reset()
        backend = self._redis()
        if backend is not None:
            try:
                backend.reset()
            except Exception:
                pass


limiter = _Limiter()


def client_ip(request: Request) -> str:
    # Behind a reverse proxy, uvicorn's --proxy-headers sets request.client from X-Forwarded-For
    # for trusted proxies only; the header itself is never trusted here.
    return request.client.host if request.client else "unknown"


def enforce(request: Request, bucket: str, limit: int) -> None:
    if not limiter.hit(f"{bucket}:{client_ip(request)}", limit):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again in a minute.")
