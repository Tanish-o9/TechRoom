# TechRoom — Known Limitations & Operational Notes

## 1. Degraded Behavior When Redis Pub/Sub Is Unavailable
- **WebSocket Fanout (`ARCH-01`)**: `_RoomConnectionManager` in `backend/app/api/v1/engineering.py` falls back to `degraded_local_only` mode when Redis is unreachable or `publish()` fails. Messages are delivered only to WebSockets connected to the originating worker; cross-worker delivery is **not** performed during the outage.
- **Observability**: Every failure logs an `ERROR`/`WARNING` and updates `room_ws_manager.status()`, which is exposed at `GET /api/v1/health/ready` under `ws_pubsub.mode = "degraded_local_only"` and `ws_pubsub.last_error`.
- **Single-Use WS Tickets (`SEC-07`)**: In `ENVIRONMENT=production` (or when `ALLOW_DEV_IN_MEMORY_FALLBACK=false`), Redis unavailability **fails closed** — `_consume_ws_ticket()` returns `False` and new WebSocket handshakes are rejected with `1008` rather than allowing replayable tickets.

## 2. Sandbox Docker Socket Isolation
- `sandbox-runner` isolates the public-facing `api` container from `/var/run/docker.sock`, enforces `ALLOWED_SANDBOX_IMAGES`, `BoundedSemaphore(4)` concurrency, `16 KB` output caps, and `docker rm -f` cleanup.
- However, `sandbox-runner` itself still mounts `/var/run/docker.sock` in `docker-compose.prod.yml`. High-assurance multi-tenant deployments should run `sandbox-runner` on a dedicated VM/node with **gVisor (`runsc`)** or **Firecracker microVMs**.

## 3. Local Development Host Constraints
- Docker Desktop daemon is not running on the Windows development host (`npipe:////./pipe/dockerDesktopLinuxEngine` unavailable), so live PostgreSQL 16, Redis 7, Qdrant, Celery, and Docker container execution tests cannot run locally and must run via [.github/workflows/staging-validation.yml](file:///c:/Users/tanis/Projects/TechRoom/.github/workflows/staging-validation.yml) or a Docker-enabled staging host.
