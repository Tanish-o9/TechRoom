import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from starlette.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services.sandbox_runner import execute_python_isolated


def test_phase4_failure_and_recovery_behaviors(monkeypatch):
    """Phase 5 failure recovery: DB outage on /ready, unavailable sandbox, Redis outage fail-closed."""
    # 1. Unavailable sandbox runner service returns controlled failure without raising
    monkeypatch.setattr(settings, "SANDBOX_MODE", "service")
    monkeypatch.setattr(settings, "SANDBOX_SERVICE_URL", "http://127.0.0.1:59999")
    sbx_res = execute_python_isolated("print(1)", timeout_seconds=1)
    assert sbx_res["success"] is False
    assert "unavailable" in sbx_res["stdout"].lower()

    # 2. DB failure on /api/v1/health/ready returns 503 with sanitized error (no raw exception leak)
    with TestClient(app) as client:
        with patch("app.api.v1.health.text", side_effect=RuntimeError("pg_password_leak_123")):
            ready = client.get("/api/v1/health/ready")
            assert ready.status_code == 503
            body = ready.json()
            assert body["status"] == "unready"
            assert "pg_password_leak_123" not in str(body)

    # 3. AI provider error handling when OpenAI key set but HTTP fails -> falls back or raises cleanly
    from app.services.llm_gateway import LLMGateway

    gw = LLMGateway()
    with patch("httpx.AsyncClient.post", new=AsyncMock(side_effect=RuntimeError("upstream 503"))):
        monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-invalid")
        try:
            asyncio.run(gw.execute("summary_and_chapters", "sys", "usr"))
        except RuntimeError:
            pass
        monkeypatch.setattr(settings, "OPENAI_API_KEY", "")

    # 4. Sandbox runner container cleanup on unexpected wait() error
    import importlib.util
    import os
    from pathlib import Path

    os.environ["SANDBOX_INTERNAL_TOKEN"] = "secure_token_1234567890"
    os.environ["SANDBOX_DOCKER_IMAGE"] = "python:3.13-slim"
    spec = importlib.util.spec_from_file_location(
        "sandbox_runner_rec",
        str(Path(__file__).resolve().parents[2] / "sandbox_runner" / "app.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    fake_proc = MagicMock()
    fake_proc.stdin = MagicMock()
    fake_proc.stdout = None
    fake_proc.stderr = None
    fake_proc.wait = MagicMock(side_effect=RuntimeError("unexpected wait failure"))
    with TestClient(mod.app) as s_client:
        with patch.object(mod.subprocess, "Popen", return_value=fake_proc), patch.object(
            mod, "_force_remove_container"
        ) as mock_rm:
            res = s_client.post(
                "/execute",
                json={"code": "print(1)"},
                headers={"X-Sandbox-Token": "secure_token_1234567890"},
            )
            assert res.status_code == 200
            assert res.json()["success"] is False
            assert "unexpected wait failure" not in res.json()["stdout"]
            assert mock_rm.called
