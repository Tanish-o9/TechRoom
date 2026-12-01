import hashlib
import hmac
import time

import pytest
from starlette.testclient import TestClient

from app.core.config import Settings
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
        Settings(ENVIRONMENT="production", SECRET_KEY="short", DATABASE_URL="postgresql+asyncpg://u:p@h/db", SANDBOX_MODE="docker")

    with pytest.raises(ValueError, match="SQLite"):
        Settings(ENVIRONMENT="production", SECRET_KEY="x" * 40, DATABASE_URL="sqlite+aiosqlite:///./t.db", SANDBOX_MODE="docker")

    with pytest.raises(ValueError, match="SANDBOX_MODE=docker"):
        Settings(ENVIRONMENT="production", SECRET_KEY="x" * 40, DATABASE_URL="postgresql+asyncpg://u:p@h/db", SANDBOX_MODE="local_ast")

    valid = Settings(ENVIRONMENT="production", SECRET_KEY="x" * 40, DATABASE_URL="postgresql+asyncpg://u:p@h/db", SANDBOX_MODE="docker")
    assert valid.ENVIRONMENT == "production"


def test_sandbox_runner_execution_and_isolation():
    ok = execute_python_isolated("print(6 * 7)")
    assert ok["success"] is True
    assert "42" in ok["stdout"]

    blocked = execute_python_isolated("import os\nprint(os.getcwd())")
    assert blocked["success"] is False
    assert "Security policy violation" in blocked["stdout"]


def test_websocket_room_realtime_chat_and_presence():
    with TestClient(app) as client:
        with client.websocket_connect("/api/v1/engineering/rooms/room_test_1/ws") as ws1:
            presence1 = ws1.receive_json()
            assert presence1 == {"type": "presence", "participants": 1}

            with client.websocket_connect("/api/v1/engineering/rooms/room_test_1/ws") as ws2:
                # Both receive presence=2
                p1 = ws1.receive_json()
                p2 = ws2.receive_json()
                assert p1["participants"] == 2
                assert p2["participants"] == 2

                ws1.send_json({"type": "chat", "user": "alice", "text": "Inspect Raft commitIndex!"})
                msg1 = ws1.receive_json()
                msg2 = ws2.receive_json()
                assert msg1["text"] == "Inspect Raft commitIndex!"
                assert msg2["user"] == "alice"
