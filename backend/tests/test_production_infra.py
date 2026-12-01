import hashlib
import hmac
import importlib.util
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import Settings
from app.core.security import create_ws_ticket
from app.main import app
from app.services.sandbox_runner import execute_python_isolated
from app.services.video_provider import CloudflareStreamProvider


def test_cloudflare_hmac_webhook_verification():
    provider = CloudflareStreamProvider()
    provider.webhook_secret = "super_secret_cf_key"
    body = b'{"uid":"vid123","status":{"state":"ready"}}'
    ts = str(int(time.time()))
    sig = hmac.new(b"super_secret_cf_key", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()

    assert provider.verify_webhook_signature(f"time={ts},sig1={sig}", body) is True
    assert provider.verify_webhook_signature(f"time={ts},sig1=deadbeef", body) is False
    assert provider.verify_webhook_signature("time=1000000,sig1=" + sig, body) is False


def test_production_config_validation():
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="short",
            DATABASE_URL="postgresql+asyncpg://u:p@h/db",
            SANDBOX_MODE="service",
            SANDBOX_INTERNAL_TOKEN="t" * 20,
        )

    with pytest.raises(ValueError, match="SQLite"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="x" * 40,
            DATABASE_URL="sqlite+aiosqlite:///./t.db",
            SANDBOX_MODE="service",
            SANDBOX_INTERNAL_TOKEN="t" * 20,
        )

    with pytest.raises(ValueError, match="SANDBOX_MODE=service"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="x" * 40,
            DATABASE_URL="postgresql+asyncpg://u:p@h/db",
            SANDBOX_MODE="local_ast",
            SANDBOX_INTERNAL_TOKEN="t" * 20,
        )

    with pytest.raises(ValueError, match="SANDBOX_INTERNAL_TOKEN"):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="x" * 40,
            DATABASE_URL="postgresql+asyncpg://u:p@h/db",
            SANDBOX_MODE="service",
            SANDBOX_INTERNAL_TOKEN="short",
        )

    valid = Settings(
        ENVIRONMENT="production",
        SECRET_KEY="x" * 40,
        DATABASE_URL="postgresql+asyncpg://u:p@h/db",
        SANDBOX_MODE="service",
        SANDBOX_INTERNAL_TOKEN="t" * 20,
    )
    assert valid.ENVIRONMENT == "production"


def test_sandbox_runner_execution_and_service_auth():
    ok = execute_python_isolated("print(6 * 7)")
    assert ok["success"] is True
    assert "42" in ok["stdout"]

    blocked = execute_python_isolated("import os\nprint(os.getcwd())")
    assert blocked["success"] is False
    assert "Security policy violation" in blocked["stdout"]

    # Verify standalone sandbox_runner microservice rejects unauthorized requests
    os.environ["SANDBOX_INTERNAL_TOKEN"] = "internal_secret_token_12345"
    spec = importlib.util.spec_from_file_location(
        "sandbox_runner_app",
        str(Path(__file__).resolve().parents[2] / "sandbox_runner" / "app.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    with TestClient(mod.app) as s_client:
        unauth = s_client.post("/execute", json={"code": "print(1)"})
        assert unauth.status_code == 401
        wrong = s_client.post("/execute", json={"code": "print(1)"}, headers={"X-Sandbox-Token": "wrong"})
        assert wrong.status_code == 401


def test_alembic_fresh_upgrade_and_downgrade():
    """Verify full Alembic migration chain (0000_base -> 0001_ecosystem) and downgrade on fresh DB."""
    backend_dir = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "alembic_fresh.db"
        env = os.environ.copy()
        env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path.as_posix()}"

        up = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=str(backend_dir),
            env=env,
            capture_output=True,
            text=True,
        )
        assert up.returncode == 0, f"Alembic upgrade failed: {up.stderr}"

        sync_engine = create_engine(f"sqlite:///{db_path.as_posix()}")
        tables = set(inspect(sync_engine).get_table_names())
        assert {"users", "channels", "videos", "user_profiles", "channel_members", "upload_sessions", "playlists"}.issubset(tables)
        sync_engine.dispose()

        down = subprocess.run(
            [sys.executable, "-m", "alembic", "downgrade", "base"],
            cwd=str(backend_dir),
            env=env,
            capture_output=True,
            text=True,
        )
        assert down.returncode == 0, f"Alembic downgrade failed: {down.stderr}"


def test_websocket_room_auth_and_realtime_chat():
    with TestClient(app) as client:
        # Register two real users and create a public engineering room
        for uname, email in [("alice_ws", "alice_ws@example.com"), ("bob_ws", "bob_ws@example.com")]:
            client.post(
                "/api/v1/auth/register",
                json={"username": uname, "email": email, "password": "StrongPassword123!"},
            )
        tok1 = client.post(
            "/api/v1/auth/login",
            json={"email": "alice_ws@example.com", "password": "StrongPassword123!"},
        ).json()["access_token"]
        tok2 = client.post(
            "/api/v1/auth/login",
            json={"email": "bob_ws@example.com", "password": "StrongPassword123!"},
        ).json()["access_token"]
        h1 = {"Authorization": f"Bearer {tok1}"}
        h2 = {"Authorization": f"Bearer {tok2}"}

        room_id = client.post(
            "/api/v1/engineering/rooms",
            json={"title": "WS Infra Room", "topic": "Distributed Systems", "visibility": "public"},
            headers=h1,
        ).json()["id"]

        # 1. Missing ticket rejected (1008)
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws"):
                pass

        # 2. Invalid ticket rejected
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket=invalid.jwt.token"):
                pass

        # 3. Expired ticket rejected
        expired_ticket = create_ws_ticket("u1", "alice_ws", room_id, expires_seconds=-10)
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={expired_ticket}"):
                pass

        # 4. Wrong-room ticket rejected (unauthorized room access)
        wrong_room_ticket = create_ws_ticket("u1", "alice_ws", "other_room", expires_seconds=60)
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={wrong_room_ticket}"):
                pass

        # 5. Valid tickets allow multi-user room communication & enforce verified DB username
        t1 = client.post(f"/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=h1).json()["ticket"]
        t2 = client.post(f"/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=h2).json()["ticket"]

        with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={t1}") as ws1:
            assert ws1.receive_json() == {"type": "presence", "participants": 1}

            with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={t2}") as ws2:
                assert ws1.receive_json()["participants"] == 2
                assert ws2.receive_json()["participants"] == 2

                # Even if client tries to spoof user="admin", server enforces verified DB user="alice_ws"
                ws1.send_json({"type": "chat", "user": "spoofed_admin", "text": "Inspect Raft commitIndex!"})
                msg1 = ws1.receive_json()
                msg2 = ws2.receive_json()
                assert msg1["user"] == "alice_ws"
                assert msg2["user"] == "alice_ws"
                assert msg2["text"] == "Inspect Raft commitIndex!"
