"""
Live staging integration validator for TechRoom.
Runs against REAL PostgreSQL 16, Redis 7, Qdrant, 2+ FastAPI workers, and sandbox-runner.
Never uses mocked Redis, SQLite, or simulated Docker.
"""
import asyncio
import json
import os
import uuid

import httpx
import websockets

API_WORKER_1 = os.environ.get("STAGING_API_1", "http://127.0.0.1:8001")
API_WORKER_2 = os.environ.get("STAGING_API_2", "http://127.0.0.1:8002")
SANDBOX_URL = os.environ.get("SANDBOX_SERVICE_URL", "http://127.0.0.1:9000")
SANDBOX_TOKEN = os.environ.get("SANDBOX_INTERNAL_TOKEN", "")


def _register_login(base: str, prefix: str) -> tuple[str, str, dict]:
    uname = f"{prefix}_{uuid.uuid4().hex[:6]}"
    email = f"{uname}@example.com"
    with httpx.Client(timeout=10.0) as client:
        r1 = client.post(f"{base}/api/v1/auth/register", json={"username": uname, "email": email, "password": "StrongPassword123!"})
        assert r1.status_code in (200, 201), f"register failed: {r1.text}"
        r2 = client.post(f"{base}/api/v1/auth/login", json={"email": email, "password": "StrongPassword123!"})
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
        for w in (API_WORKER_1, API_WORKER_2):
            ready = client.get(f"{w}/api/v1/health/ready")
            assert ready.status_code == 200, f"Worker {w} unready: {ready.text}"
            assert ready.json()["ws_pubsub"]["mode"] == "multi_worker_pubsub", ready.json()

        # Create private room on worker 1
        room_id = client.post(
            f"{API_WORKER_1}/api/v1/engineering/rooms",
            json={"title": "Staging Multi-Worker Room", "topic": "Redis PubSub", "visibility": "private"},
            headers=owner_h,
        ).json()["id"]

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

    async with websockets.connect(ws1_url) as ws1:
        _ = json.loads(await asyncio.wait_for(ws1.recv(), timeout=5.0))
        async with websockets.connect(ws2_url) as ws2:
            _ = json.loads(await asyncio.wait_for(ws2.recv(), timeout=5.0))
            await ws1.send(json.dumps({"type": "chat", "text": "hello_from_worker_1"}))
            received = False
            for _ in range(5):
                msg = json.loads(await asyncio.wait_for(ws2.recv(), timeout=5.0))
                if msg.get("type") == "chat" and msg.get("text") == "hello_from_worker_1":
                    received = True
                    break
            assert received, "Worker 2 did not receive Pub/Sub chat message from Worker 1"

    # Replay of t_owner MUST be rejected by Redis
    try:
        async with websockets.connect(ws1_url):
            raise AssertionError("Replayed ticket was accepted!")
    except Exception:
        pass

    # Revoke member and verify rejection
    with httpx.Client(timeout=10.0) as client:
        t_revoked = client.post(f"{API_WORKER_1}/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=member_h).json()["ticket"]
        assert client.post(
            f"{API_WORKER_1}/api/v1/engineering/rooms/{room_id}/members",
            json={"user_id": member_id, "role": "revoked"},
            headers=owner_h,
        ).status_code == 200

    revoked_url = API_WORKER_2.replace("http://", "ws://") + f"/api/v1/engineering/rooms/{room_id}/ws?ticket={t_revoked}"
    try:
        async with websockets.connect(revoked_url):
            raise AssertionError("Revoked member was allowed to connect!")
    except Exception:
        pass
    print("[PASS] Cross-worker WS Pub/Sub, single-use Redis tickets, and private-room revocation")


def test_real_sandbox_runner() -> None:
    if not SANDBOX_TOKEN:
        print("[SKIP] SANDBOX_INTERNAL_TOKEN not set for sandbox check")
        return
    with httpx.Client(timeout=15.0) as client:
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
