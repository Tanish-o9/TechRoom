import asyncio
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from starlette.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services.llm_gateway import LLMGateway


def test_phase5_provider_health_diagnostics_and_no_secret_leak(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "gm-fake-secret-999")
    with TestClient(app) as client:
        res = client.get("/api/v1/health/ready")
        assert res.status_code == 200
        body = res.json()
        assert "providers" in body
        assert body["providers"]["gemini"] == "configured"
        assert "gm-fake-secret-999" not in str(body)


def test_phase5_llm_gateway_gemini_rag_routing_and_retry(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "gm-test")

    gw = LLMGateway()
    rate_resp = MagicMock(status_code=429, request=MagicMock())
    ok_resp = MagicMock(status_code=200)
    ok_resp.raise_for_status = MagicMock()
    ok_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": '{"answer": "Gemini grounded answer", "citations": []}'}]}}]
    }

    with patch("httpx.AsyncClient.post", new=AsyncMock(side_effect=[rate_resp, ok_resp])) as mock_post:
        out = asyncio.run(gw.execute("rag_qa", "sys", "usr " + uuid.uuid4().hex))
        assert out["result"]["answer"] == "Gemini grounded answer"
        assert mock_post.await_count == 2
        assert "generativelanguage.googleapis.com" in mock_post.call_args[0][0]


def test_phase5_webhook_processing_failure_and_recovery():
    tag = uuid.uuid4().hex[:8]
    u = {"username": f"p5_{tag}", "email": f"p5_{tag}@example.com", "password": "StrongPassword123!", "role": "creator"}
    with TestClient(app) as client:
        client.post("/api/v1/auth/register", json=u)
        tok = client.post("/api/v1/auth/login", json={"email": u["email"], "password": u["password"]}).json()["access_token"]
        h = {"Authorization": f"Bearer {tok}"}

        cid = client.post("/api/v1/channels", json={"title": "P5 Chan", "handle": f"p5-{tag}"}, headers=h).json()["id"]
        up = client.post(
            "/api/v1/videos/upload-sessions",
            json={"channel_id": cid, "title": "P5 Webhook Video", "filename": "v.mp4", "content_type": "video/mp4", "file_size_bytes": 1024},
            headers=h,
        ).json()
        vid = up["video_id"]

        # Error webhook marks video failed
        err_wh = client.post(
            "/api/v1/videos/webhook",
            json={"event_id": f"err-{tag}", "uid": f"mock_stream_{vid}", "status": {"state": "error"}},
            headers={"Webhook-Signature": "valid_mock_signature"},
        )
        assert err_wh.status_code == 200
        studio = client.get("/api/v1/videos/studio/my-videos", headers=h).json()["videos"]
        assert any(v["id"] == vid and v["status"] == "failed" for v in studio)

        # Subsequent ready webhook recovers status to ready
        ok_wh = client.post(
            "/api/v1/videos/webhook",
            json={"event_id": f"ok-{tag}", "uid": f"mock_stream_{vid}", "duration": 120, "status": {"state": "ready"}},
            headers={"Webhook-Signature": "valid_mock_signature"},
        )
        assert ok_wh.status_code == 200
        studio2 = client.get("/api/v1/videos/studio/my-videos", headers=h).json()["videos"]
        assert any(v["id"] == vid and v["status"] == "ready" for v in studio2)


def test_phase6_cors_honors_allowed_origins(monkeypatch):
    from app.main import create_application

    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", "https://staging.techroom.dev")
    staging_app = create_application()
    with TestClient(staging_app) as client:
        ok = client.options(
            "/api/v1/health",
            headers={"Origin": "https://staging.techroom.dev", "Access-Control-Request-Method": "GET"},
        )
        assert ok.headers.get("access-control-allow-origin") == "https://staging.techroom.dev"

        bad = client.options(
            "/api/v1/health",
            headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"},
        )
        assert bad.headers.get("access-control-allow-origin") is None
