# TechRoom — Staging Deployment & Validation Report

**Date:** 2026-12-05  
**Latest Verified CI Commit:** `d637b19` (`main`)  
**Phase 6 Overlay Added:** `docker-compose.staging.yml`  
**External Cloud Staging Deployment:** **BLOCKED** (No external staging host provisioned locally; Docker Desktop daemon stopped on Windows host)

---

## 1. Staging Infrastructure Architecture

- **Compose Base + Overlay**: `docker-compose.yml` + `docker-compose.staging.yml`
- **Reverse Proxy**: `Caddyfile` (`/api/*` -> `api:8000`, SPA `/srv/frontend`, HSTS, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`)
- **Database**: `postgres:16-alpine` (Alembic migrations `0000` → `0003`)
- **Cache / PubSub / Rate Limit / Revocation**: `redis:7-alpine`
- **Vector Store**: `qdrant/qdrant:latest`
- **Sandbox Runner**: `sandbox_runner` (`python:3.13-slim` isolated execution containers)
- **Workers**: Multi-worker `uvicorn app.main:app` + `celery -A app.worker.celery_app worker`

---

## 2. Live CI Staging Validation Ledger

### Phase 4.1 / 4.2 / 5 CI Runs (Observed `success`)
- **Run `46690706476`** (`b801b38`): `TechRoom Staging Integration` — `success` (PG16 migrations `head -> 0001_ecosystem -> head`, 2-worker API Pub/Sub, WS ticket single-use & revoked member rejection, Docker sandbox execution `42` + timeout + 16 KB truncation + 0 leaked containers).
- **Runs `46705190601`, `46705190875`, `46705190855`** (`858151d`): `Phase 4.1 Live Validation & PG16 Benchmark`, `TechRoom Staging Integration`, `TechRoom CI` — all `success` (includes live Qdrant & Redis 7 revocation).
- **Runs `47506628398`, `47506628342`, `47506628305`** (`d637b19`): All 3 workflows — `success` (includes full-schema PG16 backup/restore verification across all tables, FKs, uniques, indexes, plus 25–200 user load tests).

---

## 3. Phase 6 Staging Gaps Closed & Remaining Blockers

- **Closed in Phase 6**:
  - `backend/app/main.py` now parses `settings.ALLOWED_ORIGINS` in staging/production instead of hardcoding `http://localhost:5173`.
  - `docker-compose.staging.yml` sets `ENVIRONMENT=staging`, `ALLOW_DEV_IN_MEMORY_FALLBACK=false`, `ALLOWED_ORIGINS`, `QDRANT_URL`, and `QDRANT_API_KEY`.
  - `scripts/backup_staging.sh` automates `pg_dump` + Qdrant collection snapshot.
- **Remaining Blockers for Live Cloud Staging**:
  - Provision a Docker-capable Linux host with DNS pointing `${TECHROOM_DOMAIN}` to Caddy (`80/443`).
  - Populate `.env` with real Cloudflare Stream, OpenAI, Gemini, and Qdrant secrets and run `docker compose -f docker-compose.yml -f docker-compose.staging.yml up -d --build`.
