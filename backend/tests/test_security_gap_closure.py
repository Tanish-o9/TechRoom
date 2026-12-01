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
        _, inactive_headers = _register_and_login(client, "sec05_inactive", "sec05_inactive@example.com")
        inactive_ticket = client.post(f"/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=inactive_headers).json()["ticket"]

        async def _deactivate():
            async with AsyncSessionLocal() as db:
                u = (await db.execute(select(User).where(User.username == "sec05_inactive"))).scalar_one()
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
