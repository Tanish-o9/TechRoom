# TechRoom Production Readiness Report

## 1. Verification Status Matrix

| Component | Verification Method | Status | Notes |
| --- | --- | --- | --- |
| **Database Models & Alembic Parity** | `alembic upgrade head` + SQLAlchemy metadata inspection (`test_alembic_schema_parity_with_sqlalchemy_models`) | **Code Verified (SQLite)** | Covers migrations `0000` -> `0001` -> `0002_room_membership` against all SQLAlchemy tables/columns. |
| **WebSocket Auth & User Validation (SEC-05)** | FastAPI `TestClient` + WS handshake tests (`test_sec05_ws_rejects_nonexistent_inactive_and_malformed`) | **Code Verified** | Verified nonexistent user, inactive user, missing `sub`, expired/wrong-room ticket, DB exception fail-closed. |
| **Room Visibility & Membership (SEC-06)** | FastAPI `TestClient` + private/public room + revocation tests (`test_sec06_private_room_authorization_and_revocation`) | **Code Verified** | Verified private room 403, forged ticket rejection, member grant, post-issuance revocation. |
| **Redis Fail-Closed WS Tickets (SEC-07)** | Unit tests with mocked Redis failure/timeout & simulated atomic `SET NX EX` (`test_sec07_redis_fail_closed_and_atomic_consumption`) | **Code Verified** | Verified fail-closed in `production` and when `ALLOW_DEV_IN_MEMORY_FALLBACK=False`. |
| **Sandbox Resource Limits (SEC-08)** | `sandbox_runner` FastAPI tests + `execute_python_isolated` (`test_sec08_sandbox_limits_and_cleanup`) | **Code Verified (Mocked Docker)** | Verified 16 KB output cap, timeout + `docker rm -f`, 429 semaphore cap, 401 auth, sanitized errors. |
| **Multi-Worker WS Pub/Sub Fanout (ARCH-01)** | Two `_RoomConnectionManager` workers over simulated Redis Pub/Sub (`test_arch01_multi_worker_pubsub_fanout_and_loop_prevention`) | **Code Verified (Simulated Redis)** | Verified cross-worker delivery, `origin_worker` loop prevention, `event_id` deduplication. |
| **Live Docker / PostgreSQL 16 / Redis 7** | `docker compose -f docker-compose.prod.yml` | **BLOCKED (Local Host)** | Docker Desktop daemon is not running on this Windows host; live container/PG16/Redis7 validation must run in CI/staging. |

---

## 2. Pre-Deployment Checklist

1. Set `ENVIRONMENT=production`, `ALLOW_DEV_IN_MEMORY_FALLBACK=false`, and a 32+ char `SECRET_KEY`.
2. Configure managed PostgreSQL 16 `DATABASE_URL` and run `alembic upgrade head`.
3. Configure authenticated Redis 7 (`REDIS_URL`) for rate limiting, single-use WS tickets, and Pub/Sub WS fanout.
4. Set `SANDBOX_MODE=service`, `SANDBOX_SERVICE_URL=http://sandbox-runner:9000`, and a 16+ char `SANDBOX_INTERNAL_TOKEN`.
5. Deploy `sandbox-runner` on an isolated node (ideally with gVisor/Firecracker) and verify `/health` before routing user traffic.

---

## 3. Rollback Strategy

- **Application**: Roll back container image tag to previous release (`d551186` or prior verified tag) and restart `api` + `worker` services.
- **Database**: Migration `0002_room_membership` has a clean `downgrade()` removing `engineering_room_members` and `engineering_rooms.visibility` (`alembic downgrade 0001_ecosystem`).
- **Configuration**: Emergency toggle `ALLOW_DEV_IN_MEMORY_FALLBACK` should remain `false` in production; only revert if Redis cluster is degraded and single-worker mode is temporarily enforced.
