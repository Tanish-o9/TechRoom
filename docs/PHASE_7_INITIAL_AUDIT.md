# TechRoom — Phase 7 Initial Repository Audit

**Date:** 2026-12-05  
**Branch:** `main`  
**Baseline Commit:** `0c41bf4`  
**Target Cloud / Region:** AWS `ap-south-1` (Mumbai)

---

## 1. Local Tooling & Environment Observations

- **AWS CLI v2**: Installed (`C:\Users\tanis\AppData\Local\Programs\Amazon\AWSCLIV2\aws.exe`).
- **Docker CLI**: Installed (`C:\Program Files\Docker\Docker\resources\bin\docker.exe`), local daemon not running.
- **Terraform**: Not installed locally on this Windows host.
- **External Provider Env Vars**: Unset locally (`CLOUDFLARE_STREAM_*`, `OPENAI_API_KEY`, `GEMINI_API_KEY`).
- **Domain**: Not registered (`staging.<YOUR_DOMAIN>`).

---

## 2. Inspected Infrastructure & Application Files

1. **Docker Compose (`docker-compose.yml`, `docker-compose.prod.yml`, `docker-compose.staging.yml`)**:
   - `docker-compose.prod.yml` defines `internal` bridge network and services: `postgres` (`postgres:16-alpine`), `redis` (`redis:7-alpine`), `qdrant` (`qdrant/qdrant:latest`), `sandbox-runner` (`./sandbox_runner/Dockerfile`), `api` (`./backend/Dockerfile`, 4 uvicorn workers), `worker` (`celery -A app.worker.celery_app worker --concurrency=4`), and `caddy` (`caddy:2-alpine`, ports `80:80` and `443:443`).
   - Persistent volumes: `postgres_data`, `redis_data`, `qdrant_storage`, `caddy_data`, `caddy_config`.
   - **Gaps identified**:
     - `qdrant`, `sandbox-runner`, `api`, `worker`, and `caddy` in `docker-compose.prod.yml` lack explicit `healthcheck` definitions (or `condition: service_healthy` for `qdrant` / `api`).
     - `docker-compose.staging.yml` sets `ENVIRONMENT=staging`, `ALLOW_DEV_IN_MEMORY_FALLBACK=false`, `ALLOWED_ORIGINS`, `QDRANT_URL`, and `QDRANT_API_KEY`, and passes `CLOUDFLARE_*` / `OPENAI_API_KEY` / `GEMINI_API_KEY` only via `docker-compose.prod.yml` (`worker` in `docker-compose.prod.yml` lacks `CLOUDFLARE_*` if needed, though transcription uses `OPENAI_API_KEY` + `QDRANT_URL`).
     - `worker` does NOT configure `celery beat` (`backend/app/worker.py` has no `beat_schedule`), so Celery Beat is not needed.
2. **Backend Configuration (`backend/app/core/config.py`)**:
   - `validate_production_settings` validates `SECRET_KEY`, PostgreSQL `DATABASE_URL`, `SANDBOX_MODE=service`, and `SANDBOX_INTERNAL_TOKEN` when `ENVIRONMENT == "production"`, not `"staging"`. Staging compose/deploy scripts must enforce these same checks.
3. **Health Endpoints (`backend/app/api/v1/health.py`)**:
   - `GET /api/v1/health` (liveness) and `GET /api/v1/health/ready` (readiness: DB `SELECT 1`, `ws_pubsub` status, and non-secret `providers` diagnostics).
4. **Caddy (`Caddyfile`)**:
   - Serves `{$TECHROOM_DOMAIN:localhost}` with gzip/zstd, HSTS, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `/api/*` -> `api:8000` (includes WebSocket upgrades), and SPA `/srv/frontend`.
   - **Gap identified**: No configurable ACME CA (`CADDY_ACME_CA`) for Let's Encrypt staging vs production testing, and no explicit `request_body` limit or access logging configuration.
5. **CI Workflows (`.github/workflows/`)**:
   - `ci.yml`, `performance-smoke.yml`, `phase-4-1-live-validation.yml`, `staging-validation.yml`. No AWS OIDC staging deploy workflow exists yet.
6. **Backup Script (`scripts/backup_staging.sh`)**:
   - Performs local `pg_dump` and Qdrant snapshot `POST`, but lacks S3 encrypted upload, integrity verification, retention cleanup, and restore documentation.
