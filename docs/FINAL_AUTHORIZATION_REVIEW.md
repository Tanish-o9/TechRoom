# TechRoom — Final Authorization Review

**Commit Reviewed:** `cb6abde` → Hardened on `main`  
**Scope:** Engineering Room Role Management (`SEC-06`), WebSocket Authentication & User Validation (`SEC-05`), Fail-Closed Ticket Consumption (`SEC-07`), Sandbox Isolation (`SEC-08`), Multi-Worker Pub/Sub (`ARCH-01`).

---

## 1. Room Role Escalation Fix (`POST /api/v1/engineering/rooms/{room_id}/members`)

### Previous Vulnerability
Any user with `moderator` role in `engineering_room_members` passed the `role in {"owner", "moderator"}` check and could:
- Promote themselves or another user to `"owner"`.
- Demote or revoke the actual room owner/host.
- Passing a nonexistent `user_id` could trigger an unhandled database `IntegrityError` under foreign key constraints (PostgreSQL).

### Implemented Controls ([engineering.py](file:///c:/Users/tanis/Projects/TechRoom/backend/app/api/v1/engineering.py))
1. **Target User Validation**: Looks up `User` by `payload.user_id` before any membership mutation and returns `404 Not Found` (`Target user not found`) if missing.
2. **Owner-Only `owner` Assignment**: Only the room host (`room.host_id == current_user.id`) or an existing `owner` member (`actor_membership.role == "owner"`) may assign or transfer `"owner"`. Moderators receive `403 Forbidden`.
3. **Owner Protection**: Moderators cannot demote or revoke `room.host_id` or any member whose existing role is `"owner"` (`403 Forbidden`).
4. **Role Model Preserved**: Retains `owner`, `moderator`, `member`, and `revoked` via Pydantic pattern validation.
5. **Unauthorized Callers Blocked**: Non-members and `member`/`revoked` users receive `403 Forbidden`.

---

## 2. Authorization & Security Matrix

| Endpoint / Flow | Enforcement | Verification Test |
| --- | --- | --- |
| `POST /engineering/rooms/{id}/members` | Owner/host for `owner` assignment & owner edits; moderators limited to non-owner members; 404 for invalid target user | `test_sec06_role_escalation_and_invalid_target_protection` (mocked-free FastAPI + SQLite) |
| `POST /engineering/rooms/{id}/ws-ticket` | Active user + `_check_room_access` (`public` or non-revoked member/host) | `test_sec06_private_room_authorization_and_revocation` |
| `WS /engineering/rooms/{id}/ws` | Single-use `jti` (`SET NX EX`), fail-closed DB `User.is_active` + live `_check_room_access` revalidation | `test_sec05_ws_rejects_nonexistent_inactive_and_malformed`, `test_websocket_ticket_replay_rejected` |
| `GET /api/v1/health/ready` | Sanitizes DB errors (`Database connectivity check failed`) and exposes `ws_pubsub` health | `test_arch01_pubsub_reconnect_shutdown_and_degraded_observability` |
