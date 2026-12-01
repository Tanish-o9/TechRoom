"""
Live staging integration validator for TechRoom.
Runs against REAL PostgreSQL 16, Redis 7, Qdrant, 2+ FastAPI workers, and sandbox-runner.
Never uses mocked Redis, SQLite, or simulated Docker, and never skips required checks.
"""
import asyncio
import json
import os
import uuid

import httpx
import websockets
from websockets.exceptions import ConnectionClosedError

API_WORKER_1 = os.environ.get("STAGING_API_1", "http://127.0.0.1:8001")
API_WORKER_2 = os.environ.get("STAGING_API_2", "http://127.0.0.1:8002")
SANDBOX_URL = os.environ.get("SANDBOX_SERVICE_URL", "http://127.0.0.1:9000")
SANDBOX_TOKEN = os.environ.get("SANDBOX_INTERNAL_TOKEN", "")

_HANDSHAKE_REJECTION_TYPES = tuple(
    cls
    for cls in (
        getattr(websockets.exceptions, "InvalidStatus", None),
        getattr(websockets.exceptions, "InvalidStatusCode", None),
    )
    if cls is not None
)


def _extract_handshake_status(exc: Exception) -> int | None:
    status_code = getattr(exc, "status_code", None)
    if status_code is not None:
        return int(status_code)
    resp = getattr(exc, "response", None)
    if resp is not None and getattr(resp, "status_code", None) is not None:
        return int(resp.status_code)
    return None


def _extract_close_code(exc: ConnectionClosedError) -> int | None:
    code = getattr(exc, "code", None)
    if code is not None:
        return int(code)
    rcvd = getattr(exc, "rcvd", None)
    if rcvd is not None and getattr(rcvd, "code", None) is not None:
        return int(rcvd.code)
    return None


async def assert_ws_rejected(url: str, reason: str) -> None:
    """
    Assert that a WebSocket connection is explicitly rejected with HTTP 401/403
    at handshake or closed with WS 1008 Policy Violation.
    Never treats timeouts, OSError, or unexpected exceptions as passing.
    """
    try:
        async with websockets.connect(url, open_timeout=5.0) as ws:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=3.0)
            except ConnectionClosedError as exc:
                close_code = _extract_close_code(exc)
                if close_code != 1008:
                    raise AssertionError(
                        f"Expected WS close 1008 for {reason}, got close code {close_code}"
                    ) from exc
                return
            raise AssertionError(
                f"Expected WebSocket rejection ({reason}), but connection stayed open and received: {msg!r}"
            )
    except _HANDSHAKE_REJECTION_TYPES as exc:
        status_code = _extract_handshake_status(exc)
        if status_code not in (401, 403):
            raise AssertionError(
                f"Expected HTTP 401/403 handshake rejection for {reason}, got status {status_code}"
            ) from exc
    except ConnectionClosedError as exc:
        close_code = _extract_close_code(exc)
        if close_code != 1008:
            raise AssertionError(
                f"Expected WS close 1008 for {reason}, got close code {close_code}"
            ) from exc


def _register_login(base: str, prefix: str) -> tuple[str, str, dict]:
    uname = f"{prefix}_{uuid.uuid4().hex[:6]}"
    email = f"{uname}@example.com"
    with httpx.Client(timeout=10.0) as client:
        r1 = client.post(
            f"{base}/api/v1/auth/register",
            json={"username": uname, "email": email, "password": "StrongPassword123!"},
        )
        assert r1.status_code in (200, 201), f"register failed: {r1.text}"
        r2 = client.post(
            f"{base}/api/v1/auth/login",
            json={"email": email, "password": "StrongPassword123!"},
        )
        assert r2.status_code == 200, f"login failed: {r2.text}"
        token = r2.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        uid = client.get(f"{base}/api/v1/auth/me", headers=headers).json()["id"]
    return uid, uname, headers


async def test_cross_worker_ws_and_auth() -> None:
    _owner_id, _, owner_h = _register_login(API_WORKER_1, "stg_owner")
    member_id, _, member_h = _register_login(API_WORKER_1, "stg_mem")
    _outsider_id, _, outsider_h = _register_login(API_WORKER_1, "stg_out")

    with httpx.Client(timeout=10.0) as client:
        # Readiness check must report multi_worker_pubsub on both workers
        worker_ids = set()
        for w in (API_WORKER_1, API_WORKER_2):
            ready = client.get(f"{w}/api/v1/health/ready")
            assert ready.status_code == 200, f"Worker {w} unready: {ready.text}"
            body = ready.json()
            assert body["ws_pubsub"]["mode"] == "multi_worker_pubsub", body
            worker_ids.add(body["ws_pubsub"]["worker_id"])
        assert len(worker_ids) == 2, f"Expected 2 distinct API workers, got {worker_ids}"

        # Create private room on worker 1
        room_res = client.post(
            f"{API_WORKER_1}/api/v1/engineering/rooms",
            json={"title": "Staging Multi-Worker Room", "topic": "Redis PubSub", "visibility": "private"},
            headers=owner_h,
        )
        assert room_res.status_code == 201, room_res.text
        room_id = room_res.json()["id"]

        # Outsider blocked from ticket
        assert client.post(f"{API_WORKER_1}/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=outsider_h).status_code == 403

        # Grant member role
        assert client.post(
            f"{API_WORKER_1}/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": member_id, "role": "member"},
            headers=owner_h,
        ).status_code == 200

        t_owner = client.post(f"{API_WORKER_1}/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=owner_h).json()["ticket"]
        t_member = client.post(f"{API_WORKER_2}/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=member_h).json()["ticket"]

    ws1_url = API_WORKER_1.replace("http://", "ws://") + f"/api/v1/engineering/rooms/{room_id}/ws?ticket={t_owner}"
    ws2_url = API_WORKER_2.replace("http://", "ws://") + f"/api/v1/engineering/rooms/{room_id}/ws?ticket={t_member}"

    async with websockets.connect(ws1_url, open_timeout=5.0) as ws1:
        _ = json.loads(await asyncio.wait_for(ws1.recv(), timeout=5.0))
        async with websockets.connect(ws2_url, open_timeout=5.0) as ws2:
            _ = json.loads(await asyncio.wait_for(ws2.recv(), timeout=5.0))
            await ws1.send(json.dumps({"type": "chat", "text": "hello_from_worker_1"}))
            received = False
            for _ in range(5):
                msg = json.loads(await asyncio.wait_for(ws2.recv(), timeout=5.0))
                if msg.get("type") == "chat" and msg.get("text") == "hello_from_worker_1":
                    received = True
                    break
            assert received, "Worker 2 did not receive Pub/Sub chat message from Worker 1"

    # Replay of t_owner MUST be explicitly rejected (403 or 1008)
    await assert_ws_rejected(ws1_url, "replayed single-use WS ticket")

    # Revoke member and verify previously issued ticket is explicitly rejected
    with httpx.Client(timeout=10.0) as client:
        t_revoked = client.post(f"{API_WORKER_1}/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=member_h).json()["ticket"]
        assert client.post(
            f"{API_WORKER_1}/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": member_id, "role": "revoked"},
            headers=owner_h,
        ).status_code == 200

    revoked_url = API_WORKER_2.replace("http://", "ws://") + f"/api/v1/engineering/rooms/{room_id}/ws?ticket={t_revoked}"
    await assert_ws_rejected(revoked_url, "revoked room member with previously issued ticket")
    print("[PASS] Cross-worker WS Pub/Sub, single-use Redis tickets, and private-room revocation")


def test_real_sandbox_runner() -> None:
    assert SANDBOX_TOKEN, "SANDBOX_INTERNAL_TOKEN must be set — refusing to skip real sandbox validation"
    with httpx.Client(timeout=15.0) as client:
        health = client.get(f"{SANDBOX_URL}/health")
        assert health.status_code == 200 and health.json().get("status") == "ok", health.text

        ok = client.post(
            f"{SANDBOX_URL}/execute",
            headers={"X-Sandbox-Token": SANDBOX_TOKEN},
            json={"code": "print(7 * 6)", "timeout_seconds": 3},
        )
        assert ok.status_code == 200 and ok.json()["success"] is True and "42" in ok.json()["stdout"], ok.text

        to = client.post(
            f"{SANDBOX_URL}/execute",
            headers={"X-Sandbox-Token": SANDBOX_TOKEN},
            json={"code": "while True: pass", "timeout_seconds": 1},
        )
        assert to.status_code == 200 and to.json()["success"] is False and "timed out" in to.json()["stdout"].lower(), to.text

        flood = client.post(
            f"{SANDBOX_URL}/execute",
            headers={"X-Sandbox-Token": SANDBOX_TOKEN},
            json={"code": "print('A' * 30000)", "timeout_seconds": 3},
        )
        assert flood.status_code == 200 and flood.json()["success"] is False and "truncated" in flood.json()["stdout"].lower(), flood.text
    print("[PASS] Real Docker sandbox execution, timeout, and output overflow protection")


if __name__ == "__main__":
    asyncio.run(test_cross_worker_ws_and_auth())
    test_real_sandbox_runner()
    print("STAGING_VALIDATION_OK")
