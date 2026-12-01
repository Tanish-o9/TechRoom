import time
from collections import defaultdict

from fastapi import HTTPException, Request, status

from app.core.config import settings

_request_buckets: dict[str, list[float]] = defaultdict(list)
_redis_client = None


async def _get_redis():
    global _redis_client
    if _redis_client is not None:
        return _redis_client
    if settings.ENVIRONMENT in ("development", "test") and "localhost" in settings.REDIS_URL:
        return None
    try:
        import redis.asyncio as aioredis
        _redis_client = aioredis.from_url(settings.REDIS_URL, decode_responses=True, socket_connect_timeout=1.0)
        await _redis_client.ping()
        return _redis_client
    except Exception:
        _redis_client = None
        return None


def rate_limit(max_requests: int = 30, window_seconds: int = 60, key_prefix: str = "rl"):
    """Distributed Redis sliding-window rate limiter with local in-memory fallback."""
    async def _limiter(request: Request):
        is_test_transport = (
            settings.ENVIRONMENT == "test" or request.url.hostname in ("test", "testserver")
        )
        if is_test_transport and request.headers.get("X-Test-RateLimit") != "1":
            return

        client_id = request.headers.get("X-Test-RateLimit-Key") or (
            request.client.host if request.client else "unknown"
        )
        bucket_key = f"{key_prefix}:{client_id}"

        redis_conn = await _get_redis()
        if redis_conn is not None:
            try:
                now_ms = int(time.time() * 1000)
                cutoff_ms = now_ms - (window_seconds * 1000)
                pipe = redis_conn.pipeline()
                pipe.zremrangebyscore(bucket_key, 0, cutoff_ms)
                pipe.zcard(bucket_key)
                pipe.zadd(bucket_key, {f"{now_ms}-{time.monotonic_ns()}": now_ms})
                pipe.expire(bucket_key, window_seconds + 5)
                _, current_count, _, _ = await pipe.execute()
                if current_count >= max_requests:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail="Rate limit exceeded. Please retry later.",
                    )
                return
            except HTTPException:
                raise
            except Exception:
                # Fall back to in-memory limiter if Redis transiently fails
                pass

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
