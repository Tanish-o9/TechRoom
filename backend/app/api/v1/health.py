import logging

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.engineering import room_ws_manager
from app.core.database import get_db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/health", tags=["Health"])

@router.get("", status_code=status.HTTP_200_OK)
async def liveness_check():
    """Liveness probe to confirm HTTP server is answering."""
    return {"status": "ok", "service": "techroom-api"}

@router.get("/ready", status_code=status.HTTP_200_OK)
async def readiness_check(db: AsyncSession = Depends(get_db)):
    """Readiness probe checking database connectivity and WS Pub/Sub state."""
    try:
        await db.execute(text("SELECT 1"))
        return {
            "status": "ready",
            "database": "healthy",
            "ws_pubsub": room_ws_manager.status(),
        }
    except Exception as exc:
        logger.error("Readiness database check failed: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unready", "database": "unhealthy", "error": "Database connectivity check failed"},
        )
