import time
from collections import defaultdict

from fastapi import HTTPException, Request, status

from app.core.config import settings

# Sliding-window in-memory rate limiter (use Redis INCR+EXPIRE in multi-worker prod)
_request_buckets: dict[str, list[float]] = defaultdict(list)


def rate_limit(max_requests: int = 30, window_seconds: int = 60, key_prefix: str = "rl"):
    async def _limiter(request: Request):
        is_test_transport = (
            settings.ENVIRONMENT == "test" or request.url.hostname == "test"
        )
        if is_test_transport and request.headers.get("X-Test-RateLimit") != "1":
            return
        client_id = request.headers.get("X-Test-RateLimit-Key") or (
            request.client.host if request.client else "unknown"
        )
        bucket_key = f"{key_prefix}:{client_id}"
        now = time.monotonic()
        cutoff = now - window_seconds
        recent = [ts for ts in _request_buckets[bucket_key] if ts > cutoff]
        if len(recent) >= max_requests:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please retry later.",
            )
        recent.append(now)
        _request_buckets[bucket_key] = recent

    return _limiter
