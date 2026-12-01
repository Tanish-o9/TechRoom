# TechRoom Security Hardening Summary

This document records the security controls implemented to close gaps **SEC-05** through **SEC-08** and **ARCH-01**, as well as remaining infrastructure-level recommendations.

---

## 1. WebSocket Authentication, User Validation & Room Authorization (SEC-05, SEC-06)

- **Single-Use Tickets (`POST /api/v1/engineering/rooms/{room_id}/ws-ticket`)**:
  - Requires authenticated, active `User` (`get_current_user` + `user.is_active` check).
  - Enforces room existence and `_check_room_access()` before issuing a 60-second JWT ticket scoped to `room_id` with a unique `jti`.
- **Fail-Closed Handshake (`WS /api/v1/engineering/rooms/{room_id}/ws`)**:
  - Rejects missing, malformed, expired, wrong-`room_id`, or missing-`sub` tickets with `WS_1008_POLICY_VIOLATION`.
  - Consumes `jti` atomically via `_consume_ws_ticket()`.
  - Revalidates `User` existence (`user is not None`), `user.is_active`, and live room membership (`_check_room_access`) inside `AsyncSessionLocal()`, failing closed on any database exception.
  - Derives `verified_user` strictly from `user.username` in the database; client-supplied usernames in WebSocket JSON messages are ignored.
- **Room Visibility & Membership (`EngineeringRoomMember`)**:
  - `EngineeringRoom.visibility` supports `"public"` and `"private"` (Alembic migration `0002_room_membership`).
  - `EngineeringRoomMember` tracks `owner`, `moderator`, `member`, and `revoked` roles per `(room_id, user_id)`.
  - Revoking a member (`role="revoked"`) blocks both future ticket issuance and already-issued tickets at WebSocket connect time.

---

## 2. Redis Fail-Closed Ticket Consumption (SEC-07)

- `_consume_ws_ticket(jti)` uses atomic Redis `SET ws_ticket:{jti} "1" NX EX 90` with a 2.0-second timeout.
- When `ENVIRONMENT == "production"` or `ALLOW_DEV_IN_MEMORY_FALLBACK` is `False`, any Redis unavailability, connection error, or timeout **fails closed** (returns `False`, rejecting the WebSocket handshake).
- In-memory fallback (`_consumed_ws_tickets`) is restricted exclusively to non-production dev/test environments when `ALLOW_DEV_IN_MEMORY_FALLBACK=True`.

---

## 3. Sandbox Resource Exhaustion Protection & Docker Socket Boundary (SEC-08)

- **Dedicated Runner Service (`sandbox_runner/app.py`)**:
  - Public API container has **no Docker socket** and communicates over an internal network using constant-time `X-Sandbox-Token` (`hmac.compare_digest`).
  - Enforces `ALLOWED_SANDBOX_IMAGES` (`python:3.13-slim`, `python:3.12-slim`).
  - Bounds concurrent executions with `threading.BoundedSemaphore(4)` (returns HTTP `429` when saturated).
  - Bounds request payload (`code <= 50,000` chars, `1 <= timeout_seconds <= 10`).
  - Streams container stdout/stderr via `subprocess.Popen` with a strict `16,384`-byte (`MAX_OUTPUT_BYTES`) cap; on overflow or timeout, kills the process and runs `docker rm -f <container_name>` for guaranteed cleanup.
  - Container flags: `--network none`, `--read-only`, `--tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m`, `--memory 128m`, `--cpus 0.5`, `--pids-limit 32`, `--ulimit fsize=1048576:1048576`, `--cap-drop ALL`, `--security-opt no-new-privileges:true`, `--user 65534:65534`.
  - Sanitizes runtime/Docker errors so internal paths, socket names, and stack traces are never returned to callers.

### Docker Socket Migration Plan (Production Architecture)

Mounting `/var/run/docker.sock` inside `sandbox-runner` isolates the public-facing API container from Docker daemon access, but `sandbox-runner` itself still holds root-equivalent control over the host Docker daemon if compromised. For high-assurance multi-tenant production:
1. **Dedicated Sandbox Host / VM**: Move `sandbox-runner` onto an isolated compute node/VM with no access to production databases, Redis, or secrets.
2. **Hardened Runtime**: Replace standard `runc` with **gVisor (`--runtime=runsc`)** or **Firecracker microVMs** (e.g., Kata Containers / AWS Firecracker) for kernel-level isolation.
3. **Egress & Seccomp**: Enforce host firewall egress blocks and a custom seccomp profile on the sandbox runtime.

---

## 4. Multi-Worker WebSocket Fanout (ARCH-01)

- `_RoomConnectionManager` assigns each worker process a unique `worker_id` (`uuid.uuid4().hex`) and subscribes to `techroom:ws:room:*` via Redis Pub/Sub during FastAPI `lifespan` startup/shutdown.
- Broadcasts deliver locally and publish an envelope `{event_id, origin_worker, payload}` to `techroom:ws:room:{room_id}`.
- Incoming Pub/Sub messages matching `origin_worker == self.worker_id` or an already-seen `event_id` (60s TTL cache) are dropped to prevent duplicate delivery and infinite rebroadcast loops.
