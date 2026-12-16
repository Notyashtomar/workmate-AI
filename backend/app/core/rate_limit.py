"""Request rate limiting.

Redis is used when it is reachable. Otherwise an in-process window is used and
the status API reports Redis as unavailable. The fallback is per process, so
the PostgreSQL deployment should run Redis for a shared limit.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict

from fastapi import HTTPException, Request

from app.core.config import get_settings

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_hits: dict[str, list[float]] = defaultdict(list)
_redis_client = None
_redis_checked = False


def redis_status() -> tuple[bool, str]:
    client = _client()
    if client is None:
        return False, "not_connected"
    try:
        client.ping()
        return True, "connected"
    except Exception as exc:  # pragma: no cover - network dependent
        return False, str(exc)


def _client():
    global _redis_client, _redis_checked
    if _redis_checked:
        return _redis_client
    _redis_checked = True
    settings = get_settings()
    if not settings.redis_url or settings.environment == "test":
        return None
    try:
        import redis

        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=0.4, socket_timeout=0.4)
        client.ping()
        _redis_client = client
    except Exception:
        logger.info("Redis is not reachable. Rate limiting will stay in this process.")
        _redis_client = None
    return _redis_client


def reset_rate_limit_state() -> None:
    """Test helper."""
    global _redis_checked, _redis_client
    with _lock:
        _hits.clear()
    _redis_checked = True
    _redis_client = None


def allow(key: str, limit: int, window_seconds: int) -> bool:
    client = _client()
    if client is not None:
        try:
            namespaced = f"rl:{key}"
            current = client.incr(namespaced)
            if current == 1:
                client.expire(namespaced, window_seconds)
            return int(current) <= limit
        except Exception:
            logger.warning("Redis rate limit failed; using the in-process window.", exc_info=True)
    now = time.time()
    with _lock:
        recent = [stamp for stamp in _hits[key] if now - stamp < window_seconds]
        if len(recent) >= limit:
            _hits[key] = recent
            return False
        recent.append(now)
        _hits[key] = recent
        return True


def enforce(key: str, limit: int, window_seconds: int) -> None:
    if not allow(key, limit, window_seconds):
        raise HTTPException(status_code=429, detail="Too many requests. Wait a moment and try again.")


def client_key(request: Request, name: str) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    host = forwarded or (request.client.host if request.client else "unknown")
    return f"{name}:{host}"
