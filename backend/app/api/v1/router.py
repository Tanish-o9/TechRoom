from fastapi import APIRouter

from app.api.v1.ai import router as ai_router
from app.api.v1.auth import router as auth_router
from app.api.v1.channels import router as channels_router
from app.api.v1.engineering import router as engineering_router
from app.api.v1.health import router as health_router
from app.api.v1.playlists import router as playlists_router
from app.api.v1.videos import comments_router
from app.api.v1.videos import router as videos_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(channels_router)
api_v1_router.include_router(videos_router)
api_v1_router.include_router(comments_router)
api_v1_router.include_router(playlists_router)
api_v1_router.include_router(ai_router)
api_v1_router.include_router(engineering_router)
