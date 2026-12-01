import asyncio
import importlib.util
import io
import os
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.v1.engineering import _consume_ws_ticket, _RoomConnectionManager
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.security import create_ws_ticket
from app.main import app
from app.models.user import User
from app.services.sandbox_runner import execute_python_isolated


def _register_and_login(client: TestClient, username: str, email: str, password: str = "StrongPass123!") -> tuple[str, dict]:
    client.post("/api/v1/auth/register", json={"username": username, "email": email, "password": password})
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    token = res.json()["access_token"]
    return token, {"Authorization": f"Bearer {token}"}


# ==========================================
# SEC-05: WebSocket User Validation
# ==========================================

def test_sec05_ws_rejects_nonexistent_inactive_and_malformed():
    with TestClient(app) as client:
        _, headers = _register_and_login(client, "sec05_active", "sec05_active@example.com")
        room_id = client.post(
            "/api/v1/engineering/rooms",
            json={"title": "SEC05 Room", "topic": "Auth", "visibility": "public"},
            headers=headers,
        ).json()["id"]

        # 1. Nonexistent / deleted user ID in ticket must be rejected
        ghost_ticket = create_ws_ticket("nonexistent_user_999", "ghost", room_id, expires_seconds=60)
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={ghost_ticket}"):
                pass

        # 2. Missing sub claim rejected
        no_sub_ticket = create_ws_ticket("", "nobody", room_id, expires_seconds=60)
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={no_sub_ticket}"):
                pass

        # 3. Inactive user rejected
        import uuid as _uuid
        inactive_suffix = _uuid.uuid4().hex[:6]
        _, inactive_headers = _register_and_login(
            client, f"sec05_inact_{inactive_suffix}", f"sec05_inact_{inactive_suffix}@example.com"
        )
        inactive_ticket = client.post(f"/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=inactive_headers).json()["ticket"]

        async def _deactivate():
            async with AsyncSessionLocal() as db:
                u = (await db.execute(select(User).where(User.username == f"sec05_inact_{inactive_suffix}"))).scalar_one()
                u.is_active = False
                await db.commit()

        asyncio.run(_deactivate())

        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={inactive_ticket}"):
                pass

        # 4. DB failure during handshake fails closed
        valid_ticket = client.post(f"/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=headers).json()["ticket"]
        with patch("app.api.v1.engineering.AsyncSessionLocal", side_effect=RuntimeError("DB unavailable")):
            with pytest.raises(WebSocketDisconnect):
                with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={valid_ticket}"):
                    pass


# ==========================================
# SEC-06: Engineering Room Authorization
# ==========================================

def test_sec06_private_room_authorization_and_revocation():
    with TestClient(app) as client:
        _, owner_h = _register_and_login(client, "sec06_owner", "sec06_owner@example.com")
        _, member_h = _register_and_login(client, "sec06_member", "sec06_member@example.com")
        _, outsider_h = _register_and_login(client, "sec06_outsider", "sec06_outsider@example.com")

        me_member = client.get("/api/v1/auth/me", headers=member_h).json()["id"]
        me_outsider = client.get("/api/v1/auth/me", headers=outsider_h).json()["id"]

        room_id = client.post(
            "/api/v1/engineering/rooms",
            json={"title": "Private War Room", "topic": "Incident", "visibility": "private"},
            headers=owner_h,
        ).json()["id"]

        # Outsider cannot get WS ticket for private room
        res_out = client.post(f"/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=outsider_h)
        assert res_out.status_code == 403

        # Even with a forged/direct ticket, outsider cannot connect via WS
        forged = create_ws_ticket(me_outsider, "sec06_outsider", room_id, expires_seconds=60)
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={forged}"):
                pass

        # Owner grants membership
        add_res = client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": me_member, "role": "member"},
            headers=owner_h,
        )
        assert add_res.status_code == 200

        # Member can now get ticket and connect
        mem_ticket_1 = client.post(f"/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=member_h).json()["ticket"]
        with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={mem_ticket_1}") as ws:
            assert ws.receive_json()["type"] == "presence"

        # Member gets a second ticket, THEN is revoked before connecting -> WS must reject!
        mem_ticket_2 = client.post(f"/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=member_h).json()["ticket"]
        rev_res = client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": me_member, "role": "revoked"},
            headers=owner_h,
        )
        assert rev_res.status_code == 200

        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={mem_ticket_2}"):
                pass


def test_sec06_role_escalation_and_invalid_target_protection():
    with TestClient(app) as client:
        _, owner_h = _register_and_login(client, "role_owner", "role_owner@example.com")
        _, mod_h = _register_and_login(client, "role_mod", "role_mod@example.com")
        _, member_h = _register_and_login(client, "role_member", "role_member@example.com")
        _, outsider_h = _register_and_login(client, "role_outsider", "role_outsider@example.com")

        owner_id = client.get("/api/v1/auth/me", headers=owner_h).json()["id"]
        mod_id = client.get("/api/v1/auth/me", headers=mod_h).json()["id"]
        member_id = client.get("/api/v1/auth/me", headers=member_h).json()["id"]
        outsider_id = client.get("/api/v1/auth/me", headers=outsider_h).json()["id"]

        room_id = client.post(
            "/api/v1/engineering/rooms",
            json={"title": "Role Guard Room", "topic": "AuthZ", "visibility": "private"},
            headers=owner_h,
        ).json()["id"]

        # Owner promotes mod_id -> moderator and adds member_id -> member
        assert client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": mod_id, "role": "moderator"},
            headers=owner_h,
        ).status_code == 200

        # Invalid/nonexistent target user returns 404 (not unhandled DB error)
        bad_target = client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": "nonexistent-user-id-404", "role": "member"},
            headers=owner_h,
        )
        assert bad_target.status_code == 404

        # Moderator CAN manage ordinary members (grant & revoke)
        assert client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": member_id, "role": "member"},
            headers=mod_h,
        ).status_code == 200
        assert client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": member_id, "role": "revoked"},
            headers=mod_h,
        ).status_code == 200

        # Moderator CANNOT promote themselves to owner
        self_esc = client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": mod_id, "role": "owner"},
            headers=mod_h,
        )
        assert self_esc.status_code == 403

        # Moderator CANNOT promote another user to owner
        other_esc = client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": member_id, "role": "owner"},
            headers=mod_h,
        )
        assert other_esc.status_code == 403

        # Moderator CANNOT demote or revoke the actual room owner
        demote_owner = client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": owner_id, "role": "member"},
            headers=mod_h,
        )
        assert demote_owner.status_code == 403
        revoke_owner = client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": owner_id, "role": "revoked"},
            headers=mod_h,
        )
        assert revoke_owner.status_code == 403

        # Ordinary member and outsider CANNOT change membership roles
        assert client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": member_id, "role": "member"},
            headers=owner_h,
        ).status_code == 200
        assert client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": outsider_id, "role": "member"},
            headers=member_h,
        ).status_code == 403
        assert client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": outsider_id, "role": "member"},
            headers=outsider_h,
        ).status_code == 403

        # Owner CAN legitimately assign/transfer owner role
        transfer = client.post(
            f"/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": mod_id, "role": "owner"},
            headers=owner_h,
        )
        assert transfer.status_code == 200
        assert transfer.json()["role"] == "owner"


# ==========================================
# SEC-07: Redis Fail-Closed Ticket Consumption
# ==========================================

def test_sec07_redis_fail_closed_and_atomic_consumption(monkeypatch):
    # 1. Fail closed when fallback disabled and Redis is None
    monkeypatch.setattr(settings, "ALLOW_DEV_IN_MEMORY_FALLBACK", False)
    with patch("app.api.v1.engineering._get_redis", new=AsyncMock(return_value=None)):
        assert asyncio.run(_consume_ws_ticket("jti-fail-closed-1")) is False

    # 2. Fail closed when Redis raises TimeoutError
    broken_redis = MagicMock()
    broken_redis.set = AsyncMock(side_effect=TimeoutError("Redis timeout"))
    with patch("app.api.v1.engineering._get_redis", new=AsyncMock(return_value=broken_redis)):
        assert asyncio.run(_consume_ws_ticket("jti-fail-closed-2")) is False

    # 3. Fail closed in production even if ALLOW_DEV_IN_MEMORY_FALLBACK is True
    monkeypatch.setattr(settings, "ALLOW_DEV_IN_MEMORY_FALLBACK", True)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with patch("app.api.v1.engineering._get_redis", new=AsyncMock(return_value=None)):
        assert asyncio.run(_consume_ws_ticket("jti-prod-fail-closed")) is False

    # 4. Concurrent atomic SET NX EX with simulated Redis store
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    store: set[str] = set()

    async def fake_set(key: str, val: str, ex: int = 90, nx: bool = True):
        if nx and key in store:
            return None
        store.add(key)
        return True

    sim_redis = MagicMock()
    sim_redis.set = fake_set

    async def _race():
        with patch("app.api.v1.engineering._get_redis", new=AsyncMock(return_value=sim_redis)):
            return await asyncio.gather(
                _consume_ws_ticket("jti-race-1"),
                _consume_ws_ticket("jti-race-1"),
            )

    r1, r2 = asyncio.run(_race())
    assert sorted([r1, r2]) == [False, True]


# ==========================================
# SEC-08: Sandbox Resource Exhaustion Protection
# ==========================================

def _load_sandbox_runner_module():
    os.environ["SANDBOX_INTERNAL_TOKEN"] = "secure_token_1234567890"
    os.environ["SANDBOX_DOCKER_IMAGE"] = "python:3.13-slim"
    spec = importlib.util.spec_from_file_location(
        "sandbox_runner_gap_test",
        str(Path(__file__).resolve().parents[2] / "sandbox_runner" / "app.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sec08_sandbox_limits_and_cleanup():
    # 1. Oversized code rejected before execution
    oversized = "x = 1\n" * 10_000
    res_big = execute_python_isolated(oversized)
    assert res_big["success"] is False
    assert "limit" in res_big["stdout"].lower()

    # 2. Local AST mode normal + excessive output truncation
    ok = execute_python_isolated("print(6 * 7)")
    assert ok["success"] is True
    assert "42" in ok["stdout"]

    flood = execute_python_isolated("print('A' * 25000)")
    assert flood["success"] is False
    assert "truncated" in flood["stdout"].lower()

    # 3. Sandbox runner service hardening: auth, output cap, timeout + docker rm -f, 429 capacity, sanitized error
    mod = _load_sandbox_runner_module()
    with TestClient(mod.app) as s_client:
        # Unauthorized request -> 401
        unauth = s_client.post("/execute", json={"code": "print(1)"}, headers={"X-Sandbox-Token": "wrong"})
        assert unauth.status_code == 401

        # Request exceeding Pydantic max_length -> 422
        too_big = s_client.post(
            "/execute",
            json={"code": "a" * 50_001},
            headers={"X-Sandbox-Token": "secure_token_1234567890"},
        )
        assert too_big.status_code == 422

        # Excessive stdout from container triggers proc.kill + docker rm -f + truncation
        fake_proc = MagicMock()
        fake_proc.stdin = io.BytesIO()
        fake_proc.stdout = io.BytesIO(b"X" * 30_000)
        fake_proc.stderr = io.BytesIO(b"")
        fake_proc.returncode = 0
        fake_proc.wait = MagicMock(return_value=0)
        with patch.object(mod.subprocess, "Popen", return_value=fake_proc), patch.object(
            mod, "_force_remove_container"
        ) as mock_rm:
            flood_res = s_client.post(
                "/execute",
                json={"code": "print('X' * 30000)"},
                headers={"X-Sandbox-Token": "secure_token_1234567890"},
            )
            assert flood_res.status_code == 200
            assert flood_res.json()["success"] is False
            assert "truncated" in flood_res.json()["stdout"].lower()
            assert mock_rm.called

        # Timeout triggers proc.kill + docker rm -f
        timeout_proc = MagicMock()
        timeout_proc.stdin = io.BytesIO()
        timeout_proc.stdout = io.BytesIO(b"")
        timeout_proc.stderr = io.BytesIO(b"")
        timeout_proc.wait = MagicMock(side_effect=subprocess.TimeoutExpired(cmd="docker", timeout=6))
        with patch.object(mod.subprocess, "Popen", return_value=timeout_proc), patch.object(
            mod, "_force_remove_container"
        ) as mock_rm_to:
            to_res = s_client.post(
                "/execute",
                json={"code": "while True: pass", "timeout_seconds": 1},
                headers={"X-Sandbox-Token": "secure_token_1234567890"},
            )
            assert to_res.status_code == 200
            assert to_res.json()["success"] is False
            assert "timed out" in to_res.json()["stdout"].lower()
            assert mock_rm_to.called

        # Concurrency semaphore saturation -> 429
        for _ in range(mod.MAX_CONCURRENT_EXECUTIONS):
            assert mod._EXECUTION_SEMAPHORE.acquire(blocking=False)
        try:
            cap_res = s_client.post(
                "/execute",
                json={"code": "print(1)"},
                headers={"X-Sandbox-Token": "secure_token_1234567890"},
            )
            assert cap_res.status_code == 429
        finally:
            for _ in range(mod.MAX_CONCURRENT_EXECUTIONS):
                mod._EXECUTION_SEMAPHORE.release()

        # Docker daemon unavailable -> sanitized error (no internal exception string leaked)
        with patch.object(mod.subprocess, "Popen", side_effect=FileNotFoundError("/var/run/docker.sock missing")):
            unavail = s_client.post(
                "/execute",
                json={"code": "print(1)"},
                headers={"X-Sandbox-Token": "secure_token_1234567890"},
            )
            assert unavail.status_code == 200
            assert unavail.json()["success"] is False
            assert "/var/run/docker.sock" not in unavail.json()["stdout"]


# ==========================================
# ARCH-01: Redis Pub/Sub WebSocket Fanout
# ==========================================

def test_arch01_multi_worker_pubsub_fanout_and_loop_prevention():
    published: list[tuple[str, str]] = []

    async def fake_publish(channel: str, message: str):
        published.append((channel, message))
        return 1

    fake_redis = MagicMock()
    fake_redis.publish = fake_publish

    async def _get_fake_redis():
        return fake_redis

    worker_a = _RoomConnectionManager(redis_getter=_get_fake_redis)
    worker_b = _RoomConnectionManager(redis_getter=_get_fake_redis)

    ws_a = MagicMock()
    ws_a.send_json = AsyncMock()
    ws_b = MagicMock()
    ws_b.send_json = AsyncMock()

    worker_a.active_connections["room_arch"].append(ws_a)
    worker_b.active_connections["room_arch"].append(ws_b)

    async def _run_fanout():
        # Worker A broadcasts a chat message
        await worker_a.broadcast("room_arch", {"type": "chat", "user": "alice", "text": "hello cluster"})
        assert len(published) == 1
        channel, raw_envelope = published[0]

        raw_msg = {"type": "pmessage", "channel": channel, "data": raw_envelope}

        # Worker A receives its own Pub/Sub echo -> MUST ignore (no duplicate local delivery!)
        await worker_a._handle_pubsub_message(raw_msg)
        assert ws_a.send_json.await_count == 1

        # Worker B receives Worker A's Pub/Sub event -> MUST deliver once!
        await worker_b._handle_pubsub_message(raw_msg)
        assert ws_b.send_json.await_count == 1
        ws_b.send_json.assert_awaited_with({"type": "chat", "user": "alice", "text": "hello cluster"})

        # Duplicate event_id delivered again to Worker B -> MUST be deduplicated!
        await worker_b._handle_pubsub_message(raw_msg)
        assert ws_b.send_json.await_count == 1

    asyncio.run(_run_fanout())


def test_arch01_pubsub_reconnect_shutdown_and_degraded_observability():
    async def _run_lifecycle():
        attempts = 0
        delivered = asyncio.Event()
        pubsub_closed = False

        class FakePubSub:
            def __init__(self, fail_once: bool):
                self.fail_once = fail_once

            async def psubscribe(self, pattern: str):
                return None

            async def listen(self):
                if self.fail_once:
                    raise ConnectionError("transient redis drop")
                yield {
                    "type": "pmessage",
                    "channel": "techroom:ws:room:room_reconn",
                    "data": '{"event_id":"ev1","origin_worker":"remote_w","payload":{"type":"chat","text":"recovered"}}',
                }
                delivered.set()
                await asyncio.sleep(10)

            async def aclose(self):
                nonlocal pubsub_closed
                pubsub_closed = True

        class FakeRedis:
            def pubsub(self):
                nonlocal attempts
                attempts += 1
                return FakePubSub(fail_once=(attempts == 1))

            async def publish(self, channel: str, msg: str):
                raise ConnectionError("publish outage")

        async def _get_redis_inst():
            return FakeRedis()

        mgr = _RoomConnectionManager(redis_getter=_get_redis_inst)
        ws = MagicMock()
        ws.send_json = AsyncMock()
        mgr.active_connections["room_reconn"].append(ws)

        await mgr.start()
        await asyncio.wait_for(delivered.wait(), timeout=3.0)
        assert attempts >= 2
        assert mgr.status()["mode"] == "multi_worker_pubsub"
        ws.send_json.assert_awaited_with({"type": "chat", "text": "recovered"})

        # Publish failure marks status degraded_local_only (observable!)
        await mgr.broadcast("room_reconn", {"type": "chat", "text": "local_only"})
        assert mgr.status()["mode"] == "degraded_local_only"
        assert mgr.status()["last_error"] == "ConnectionError"

        await mgr.stop()
        assert pubsub_closed is True
        assert mgr.status()["pubsub_connected"] is False

    asyncio.run(_run_lifecycle())

    # Health readiness exposes ws_pubsub observability without internal exception leaks
    with TestClient(app) as client:
        ready = client.get("/api/v1/health/ready")
        assert ready.status_code == 200
        body = ready.json()
        assert "ws_pubsub" in body
        assert body["ws_pubsub"]["mode"] in {"multi_worker_pubsub", "degraded_local_only"}


def test_staging_ws_rejection_helper_rejects_false_positives():
    """Verify assert_ws_rejected never treats connection errors, timeouts, or open sockets as passes."""
    spec = importlib.util.spec_from_file_location(
        "staging_validate_mod",
        str(Path(__file__).resolve().parents[2] / "scripts" / "staging_validate.py"),
    )
    sv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sv)

    async def _run():
        # 1. OSError / network failure must NOT pass as rejection
        with patch.object(sv.websockets, "connect", side_effect=OSError("connection refused")):
            with pytest.raises(OSError):
                await sv.assert_ws_rejected("ws://127.0.0.1:9/ws", "test-oserror")

        # 2. TimeoutError must NOT pass as rejection
        with patch.object(sv.websockets, "connect", side_effect=TimeoutError("timed out")):
            with pytest.raises(TimeoutError):
                await sv.assert_ws_rejected("ws://127.0.0.1:9/ws", "test-timeout")

        # 3. Accepted open socket returning a message must fail explicitly
        class _OpenCM:
            async def __aenter__(self):
                ws = MagicMock()
                ws.recv = AsyncMock(return_value='{"type": "presence"}')
                return ws

            async def __aexit__(self, *args):
                return False

        with patch.object(sv.websockets, "connect", return_value=_OpenCM()):
            with pytest.raises(AssertionError, match="stayed open"):
                await sv.assert_ws_rejected("ws://127.0.0.1:9/ws", "test-open")

        # 4. Wrong close code (1000 instead of 1008) must fail
        from websockets.exceptions import ConnectionClosedError
        from websockets.frames import Close

        with patch.object(sv.websockets, "connect", side_effect=ConnectionClosedError(Close(1000, "normal"), None)):
            with pytest.raises(AssertionError, match="1008"):
                await sv.assert_ws_rejected("ws://127.0.0.1:9/ws", "test-wrong-close")

        # 5. Actual 1008 Policy Violation passes
        with patch.object(sv.websockets, "connect", side_effect=ConnectionClosedError(Close(1008, "policy"), None)):
            await sv.assert_ws_rejected("ws://127.0.0.1:9/ws", "test-valid-1008")

        # 6. Actual HTTP 403 handshake rejection passes (and 500 fails)
        if sv._HANDSHAKE_REJECTION_TYPES:
            hs_cls = sv._HANDSHAKE_REJECTION_TYPES[0]
            resp_403 = MagicMock()
            resp_403.status_code = 403
            try:
                err_403 = hs_cls(resp_403)
            except TypeError:
                err_403 = hs_cls(403, {})
            with patch.object(sv.websockets, "connect", side_effect=err_403):
                await sv.assert_ws_rejected("ws://127.0.0.1:9/ws", "test-valid-403")

            resp_500 = MagicMock()
            resp_500.status_code = 500
            try:
                err_500 = hs_cls(resp_500)
            except TypeError:
                err_500 = hs_cls(500, {})
            with patch.object(sv.websockets, "connect", side_effect=err_500):
                with pytest.raises(AssertionError, match="401/403"):
                    await sv.assert_ws_rejected("ws://127.0.0.1:9/ws", "test-500")

    asyncio.run(_run())
