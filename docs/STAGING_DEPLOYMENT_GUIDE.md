# TechRoom — Staging Deployment & Rollback Guide

## 1. Required Environment Variables
Configure in `.env` (never committed) or platform secrets:
- `ENVIRONMENT=production`
- `ALLOW_DEV_IN_MEMORY_FALLBACK=false`
- `TECHROOM_DOMAIN=staging.yourdomain.com`
- `SECRET_KEY` (>= 32 random chars)
- `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `DATABASE_URL=postgresql+asyncpg://...`
- `REDIS_URL=redis://redis:6379/0`, `CELERY_BROKER_URL=redis://redis:6379/1`, `CELERY_RESULT_BACKEND=redis://redis:6379/2`
- `QDRANT_URL=http://qdrant:6333`, `QDRANT_API_KEY` (if enabled)
- `SANDBOX_MODE=service`, `SANDBOX_SERVICE_URL=http://sandbox-runner:9000`, `SANDBOX_INTERNAL_TOKEN` (>= 16 chars)
- `VIDEO_PROVIDER=cloudflare`, `CLOUDFLARE_STREAM_ACCOUNT_ID`, `CLOUDFLARE_STREAM_API_TOKEN`, `CLOUDFLARE_WEBHOOK_SECRET`
- `OPENAI_API_KEY`, `GEMINI_API_KEY`

## 2. Deployment Steps (Docker Compose + Caddy + gVisor)
1. Build frontend assets: `cd frontend && npm ci && npm run build` (served from `./frontend/dist` by Caddy).
2. Validate Caddy config: `docker run --rm -e TECHROOM_DOMAIN=$TECHROOM_DOMAIN -v "$PWD/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2-alpine caddy validate --config /etc/caddy/Caddyfile`.
3. Start stack (with gVisor `runsc` overlay in production):  
   `docker compose -f docker-compose.prod.yml -f docker-compose.gvisor.yml up -d --build`
4. Verify readiness: `curl -fsS https://$TECHROOM_DOMAIN/api/v1/health/ready` (`database: healthy`, `ws_pubsub.mode: multi_worker_pubsub`, `providers` all `configured`).

## 3. Backup & Rollback
- **Database Backup**: `pg_dump -h <host> -U techroom -d techroom -f techroom_$(date +%F).sql`
- **Database Migration Rollback**: `alembic downgrade <previous_revision>`
- **Container Rollback**: `git checkout <verified_commit> && docker compose -f docker-compose.prod.yml up -d --build`
