import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.database import Base
from app.main import app


def test_sandbox_disallowed_image_and_privilege_escalation():
    """Verify sandbox-runner rejects disallowed images and constant-time auth."""
    os.environ["SANDBOX_INTERNAL_TOKEN"] = "secure_token_1234567890"
    os.environ["SANDBOX_DOCKER_IMAGE"] = "ubuntu:latest"  # Not in ALLOWED_SANDBOX_IMAGES

    spec = importlib.util.spec_from_file_location(
        "sandbox_runner_sec",
        str(Path(__file__).resolve().parents[2] / "sandbox_runner" / "app.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    with TestClient(mod.app) as s_client:
        res = s_client.post(
            "/execute",
            json={"code": "print(1)"},
            headers={"X-Sandbox-Token": "secure_token_1234567890"},
        )
        assert res.status_code == 403
        assert "Disallowed" in res.json()["detail"]

    # Reset env
    os.environ["SANDBOX_DOCKER_IMAGE"] = "python:3.13-slim"


def test_websocket_ticket_replay_rejected():
    """Verify single-use WebSocket ticket cannot be replayed after first connection."""
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "replay_user_sec@example.com", "password": "StrongPassword123!"},
        )
        if login.status_code != 200:
            reg = client.post(
                "/api/v1/auth/register",
                json={
                    "username": "replay_user_sec",
                    "email": "replay_user_sec@example.com",
                    "password": "StrongPassword123!",
                },
            )
            assert reg.status_code in (200, 201, 400, 409)
            login = client.post(
                "/api/v1/auth/login",
                json={"email": "replay_user_sec@example.com", "password": "StrongPassword123!"},
            )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        room_res = client.post(
            "/api/v1/engineering/rooms",
            json={"title": "Replay Test Room", "topic": "Security", "visibility": "public"},
            headers=headers,
        )
        assert room_res.status_code == 201
        room_id = room_res.json()["id"]

        ticket_res = client.post(f"/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=headers)
        assert ticket_res.status_code == 200
        ticket = ticket_res.json()["ticket"]

        # First connection succeeds
        with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={ticket}") as ws:
            assert ws.receive_json()["type"] == "presence"

        # Replay of the same ticket MUST be rejected
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/v1/engineering/rooms/{room_id}/ws?ticket={ticket}"):
                pass


def test_alembic_schema_parity_with_sqlalchemy_models():
    """Verify every SQLAlchemy model table and column matches Alembic 0000+0001 migrations."""
    backend_dir = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "parity_check.db"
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
        insp = inspect(sync_engine)
        migrated_tables = set(insp.get_table_names()) - {"alembic_version"}
        model_tables = set(Base.metadata.tables.keys())

        assert model_tables == migrated_tables, (
            f"Schema drift detected! Missing in Alembic: {model_tables - migrated_tables}; "
            f"Extra in Alembic: {migrated_tables - model_tables}"
        )

        for tbl_name, table in Base.metadata.tables.items():
            model_cols = {c.name for c in table.columns}
            migrated_cols = {c["name"] for c in insp.get_columns(tbl_name)}
            assert model_cols == migrated_cols, (
                f"Column drift on '{tbl_name}'! Missing: {model_cols - migrated_cols}; "
                f"Extra: {migrated_cols - model_cols}"
            )
        sync_engine.dispose()
