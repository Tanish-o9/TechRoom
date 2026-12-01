import asyncio
import logging
import time

from fastapi import HTTPException, status

from app.core.config import settings
from app.core.rate_limit import _get_redis

logger = logging.getLogger(__name__)

_revoked_jtis: dict[str, float] = {}


def _allow_fallback() -> bool:
    return settings.ALLOW_DEV_IN_MEMORY_FALLBACK and settings.ENVIRONMENT != "production"


def _prune_local() -> None:
    now = time.monotonic()
    expired = [k for k, exp in _revoked_jtis.items() if exp < now]
    for k in expired:
        del _revoked_jtis[k]


async def revoke_token_jti(jti: str | None, exp_timestamp: int | float | None = None) -> None:
    """Persist a token JTI revocation in Redis (or dev fallback), failing closed in production."""
    if not jti:
        return
    ttl = 3600
    if exp_timestamp is not None:
        ttl = max(1, int(exp_timestamp - time.time()))

    redis_conn = await _get_redis()
    if redis_conn is not None:
        try:
            await asyncio.wait_for(redis_conn.set(f"revoked_jti:{jti}", "1", ex=ttl), timeout=2.0)
            return
        except Exception as exc:
            logger.error("Redis token revocation write failed: %s", exc)
            if not _allow_fallback():
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Token revocation service unavailable",
                ) from exc
    elif not _allow_fallback():
        logger.error("Redis unavailable for token revocation in fail-closed mode")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Token revocation service unavailable",
        )

    _prune_local()
    _revoked_jtis[jti] = time.monotonic() + ttl


async def is_jti_revoked(jti: str | None) -> bool:
    """Check whether a token JTI has been revoked; fails closed in production if Redis is down."""
    if not jti:
        return False

    redis_conn = await _get_redis()
    if redis_conn is not None:
        try:
            exists = await asyncio.wait_for(redis_conn.exists(f"revoked_jti:{jti}"), timeout=2.0)
            return bool(exists)
        except Exception as exc:
            logger.error("Redis token revocation check failed: %s", exc)
            return not _allow_fallback()
    elif not _allow_fallback():
        logger.error("Redis unavailable for token revocation check in fail-closed mode")
        return True

    _prune_local()
    return jti in _revoked_jtis
