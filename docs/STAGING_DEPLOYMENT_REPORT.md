# TechRoom — Staging Deployment & Validation Report

**Date:** 2026-12-01  
**Final Status:** `AUTHORIZATION FIXED — STAGING BLOCKED`

---

## 1. Executed Checks & Evidence Ledger

| Check | Exact Command | Actual Result | Environment | Mocked vs Live | Blocker / Notes |
| --- | --- | --- | --- | --- | --- |
| **Ruff Lint** | `.venv\Scripts\ruff check backend sandbox_runner scripts/staging_validate.py` | **PASSED** (`All checks passed!`) | Windows 11 / Python 3.13.3 | Live static analysis | None |
| **Backend Pytest Suite** | `.venv\Scripts\python -m pytest backend/tests -v` | **PASSED** (`34 passed, 1 warning in 103.17s`) | Windows 11 / SQLite (`aiosqlite`) | Mixed: Live FastAPI + SQLite; Mocked/Simulated Redis & Docker `Popen` in `SEC-07`, `SEC-08`, `ARCH-01` | Live Redis/Docker covered in CI workflow |
| **Frontend Typecheck & Build** | `cd frontend; npx tsc --noEmit; npm run build` | **PASSED** (`✓ 1640 modules transformed`, `dist/` built in `28.29s`) | Windows 11 / Node / Vite 5.4.21 | Live build | None |
| **Docker Daemon Check** | `docker ps 2>&1` | **BLOCKED** (`open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified`) | Windows 11 host | Live check attempted | Docker Desktop daemon not running on dev host |
| **Live Staging Stack** | `.github/workflows/staging-validation.yml` + `scripts/staging_validate.py` | **NOT EXECUTED LOCALLY (BLOCKED)** | Prepared for `ubuntu-latest` CI / Docker host | Live PostgreSQL 16, Redis 7, Qdrant, 2 API workers, Celery, Docker `sandbox-runner` | Blocked locally by missing Docker daemon; ready to run on GitHub Actions `push` / `workflow_dispatch` |

---

## 2. Staging Readiness Artifacts Added
- [.github/workflows/staging-validation.yml](file:///c:/Users/tanis/Projects/TechRoom/.github/workflows/staging-validation.yml): Provisions PostgreSQL 16, Redis 7, Qdrant, `sandbox-runner`, 2 Uvicorn API workers, and Celery worker; runs Alembic upgrade/downgrade/re-upgrade and `scripts/staging_validate.py` plus container leak check.
- [scripts/staging_validate.py](file:///c:/Users/tanis/Projects/TechRoom/scripts/staging_validate.py): Validates real multi-worker WS Pub/Sub delivery, single-use Redis ticket consumption, private-room revocation, and real Docker sandbox execution/timeout/output-overflow.
- [docker-compose.prod.yml](file:///c:/Users/tanis/Projects/TechRoom/docker-compose.prod.yml): Explicitly sets `ALLOW_DEV_IN_MEMORY_FALLBACK=false` alongside `ENVIRONMENT=production`.
