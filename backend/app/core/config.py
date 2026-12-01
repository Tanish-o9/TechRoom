from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central application configuration with production safety validation."""
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    PROJECT_NAME: str = "TechRoom"
    ENVIRONMENT: str = "development"  # development | test | staging | production
    DEBUG: bool = False
    ALLOWED_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Databases & Queues
    DATABASE_URL: str = "sqlite+aiosqlite:///./techroom.db"
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 10
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"
    QDRANT_URL: str = "http://localhost:6333"
    QDRANT_API_KEY: str = ""

    # Security
    SECRET_KEY: str = "insecure-dev-secret-key-change-in-production-123456"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    ALLOW_DEV_IN_MEMORY_FALLBACK: bool = True

    # Video Provider (mock | cloudflare)
    VIDEO_PROVIDER: str = "mock"
    CLOUDFLARE_STREAM_ACCOUNT_ID: str = ""
    CLOUDFLARE_STREAM_API_TOKEN: str = ""
    CLOUDFLARE_WEBHOOK_SECRET: str = ""

    # AI Providers & Quotas
    OPENAI_API_KEY: str = ""
    GEMINI_API_KEY: str = ""
    LLM_GATEWAY_DEFAULT_MODEL: str = "gemini-1.5-pro"
    LLM_GATEWAY_FAST_MODEL: str = "gemini-1.5-flash"
    AI_DAILY_TOKEN_BUDGET_USER: int = 50_000
    AI_DAILY_COST_CAP_GLOBAL: float = 100.0

    # Sandboxed Code Execution (local_ast | service)
    SANDBOX_MODE: str = "local_ast"
    SANDBOX_SERVICE_URL: str = "http://sandbox-runner:9000"
    SANDBOX_INTERNAL_TOKEN: str = ""
    SANDBOX_DOCKER_IMAGE: str = "python:3.13-slim"

    # LiveKit WebRTC (for voice/video rooms)
    LIVEKIT_URL: str = ""
    LIVEKIT_API_KEY: str = ""
    LIVEKIT_API_SECRET: str = ""

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        if self.ENVIRONMENT == "production":
            if "insecure-dev-secret" in self.SECRET_KEY or len(self.SECRET_KEY) < 32:
                raise ValueError("Production requires a strong SECRET_KEY (>= 32 chars).")
            if "sqlite" in self.DATABASE_URL:
                raise ValueError("Production cannot use SQLite; configure PostgreSQL DATABASE_URL.")
            if self.SANDBOX_MODE != "service":
                raise ValueError("Production requires SANDBOX_MODE=service for isolated sandbox runner.")
            if len(self.SANDBOX_INTERNAL_TOKEN) < 16:
                raise ValueError("Production requires SANDBOX_INTERNAL_TOKEN (>= 16 chars).")
        return self


settings = Settings()
