# TechRoom — Staging Deployment & Validation Report

**Date:** 2026-12-01  
**Verified Commit SHA:** `b801b38abb0196a4191f8d75bee8e33b34370a67` (`b801b38`)  
**CI Staging Workflow Run:** https://github.com/Tanish-o9/TechRoom/actions/runs/46690706476  
**Final CI Status:** `CI workflow passed completely`

---

## 1. Infrastructure Versions (Live CI Staging)

| Component | Image / Version |
| --- | --- |
| **Runner OS** | GitHub Actions `ubuntu-latest` |
| **Python** | `3.13` |
| **PostgreSQL** | `postgres:16-alpine` |
| **Redis** | `redis:7-alpine` |
| **Qdrant** | `qdrant/qdrant:latest` |
| **Sandbox Container** | `python:3.13-slim` |
| **API Processes** | 2 independent `uvicorn app.main:app` workers (`127.0.0.1:8001`, `127.0.0.1:8002`) |
| **Background Worker** | `celery -A app.worker.celery_app worker` |

---

## 2. Live CI Staging Validation Results (Run `46690706476`)

| Step | Check | Actual Result | Environment | Mocked vs Live |
| --- | --- | --- | --- | --- |
| Step 6 | `pg_isready` + `redis-cli ping` polling | **PASSED** (`success`) | `ubuntu-latest` + PG16 + Redis 7 | **Live** |
| Step 7 | `alembic upgrade head` → `alembic downgrade 0001_ecosystem` → `alembic upgrade head` | **PASSED** (`success`) | PostgreSQL 16 | **Live** |
| Step 8 | Start `sandbox-runner`, 2 API workers (`multi_worker_pubsub` readiness polling), and Celery (`kill -0`) | **PASSED** (`success`) | `ubuntu-latest` + Redis 7 + PG16 | **Live** |
| Step 9 | `python scripts/staging_validate.py` + `docker ps -a --filter "name=techroom-sbx-"` container leak check (`0` remaining) | **PASSED** (`success`) | Live 2-worker API + Redis 7 + PG16 + Docker | **Live** |
| Step 11 | Cleanup background processes (`sandbox`, `api1`, `api2`, `celery`) | **PASSED** (`success`) | `ubuntu-latest` | **Live** |

`scripts/staging_validate.py` verified:
- Both API workers (`8001`, `8002`) running with distinct `worker_id`s and `ws_pubsub.mode == "multi_worker_pubsub"`.
- Cross-worker WebSocket Pub/Sub message delivery (`worker 1` -> `worker 2`).
- Explicit WebSocket rejection (`assert_ws_rejected`, accepting only HTTP `401/403` or WS `1008`) for replayed single-use Redis tickets and revoked room members with previously issued tickets.
- Real Docker `sandbox-runner` execution (`print(7 * 6)` -> `42`), infinite-loop timeout, `16 KB` output overflow truncation, and zero leftover `techroom-sbx-*` containers.

---

## 3. Local Development Verification Results

| Check | Exact Command | Actual Result | Mocked vs Live |
| --- | --- | --- | --- |
| **Ruff Lint** | `.venv\Scripts\ruff check backend sandbox_runner scripts/staging_validate.py` | **PASSED** (`All checks passed!`) | Live static analysis |
| **Backend Pytest Suite** | `.venv\Scripts\python -m pytest backend/tests -v` | **PASSED** (`35 passed, 5 warnings in 94.55s`) | Mixed (live FastAPI/SQLite + unit tests for `assert_ws_rejected`, mocked Redis/Docker `Popen`) |

---

## 4. Remaining Limitations
- Docker Desktop daemon is not running on the local Windows development host (`npipe:////./pipe/dockerDesktopLinuxEngine` unavailable), so live container execution runs in GitHub Actions CI rather than locally.
- `sandbox-runner` still mounts `/var/run/docker.sock` inside its isolated service; production multi-tenant deployments should migrate `sandbox-runner` to a dedicated VM with **gVisor (`runsc`)** or **Firecracker**.
