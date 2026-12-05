# TechRoom — Staging Operations Runbook

**Date:** 2026-12-05

---

## 1. Prerequisites

1. Linux host with Docker Engine & Docker Compose v2, ports `80` and `443` open.
2. DNS `A`/`AAAA` record for `${TECHROOM_DOMAIN}` pointing to the staging host.
3. `.env` file (excluded from git) containing:
   - `TECHROOM_DOMAIN`
   - `SECRET_KEY` (strong random 32+ byte secret)
   - `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`
   - `REDIS_URL`
   - `QDRANT_URL`, `QDRANT_API_KEY`
   - `CLOUDFLARE_STREAM_ACCOUNT_ID`, `CLOUDFLARE_STREAM_API_TOKEN`, `CLOUDFLARE_WEBHOOK_SECRET`
   - `OPENAI_API_KEY`, `GEMINI_API_KEY`

---

## 2. Deploy & Migrate

```bash
docker compose -f docker-compose.yml -f docker-compose.staging.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.staging.yml exec api alembic upgrade head
```

---

## 3. Health & Diagnostics

- Liveness: `curl -f https://${TECHROOM_DOMAIN}/api/v1/health/live`
- Readiness: `curl -f https://${TECHROOM_DOMAIN}/api/v1/health/ready`
- Logs: `docker compose -f docker-compose.yml -f docker-compose.staging.yml logs -f api worker caddy`

---

## 4. Backup & Restore

- **Run Backup** (PostgreSQL `pg_dump` + Qdrant snapshot):
  ```bash
  bash scripts/backup_staging.sh ./backups
  ```
- **Restore PostgreSQL**:
  ```bash
  psql "$DATABASE_URL" < ./backups/<timestamp>/postgres.sql
  ```

---

## 5. Rollback

```bash
git checkout <previous-known-good-sha>
docker compose -f docker-compose.yml -f docker-compose.staging.yml up -d --build
```
