"""Shared Redis connection (only when REDIS_URL is set)."""
from functools import lru_cache

from app.core.config import get_settings


@lru_cache
def get_redis():
    import redis
    url = get_settings().REDIS_URL
    if not url:
        raise RuntimeError("REDIS_URL is not set")
    return redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2, health_check_interval=30)
