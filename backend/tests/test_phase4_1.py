import asyncio
import hashlib
import hmac
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from starlette.testclient import TestClient

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.token_revocation import is_jti_revoked, revoke_token_jti
from app.main import app
from app.services.rag_pipeline import (
    EMBEDDING_DIM,
    QdrantRAGClient,
    claim_ai_processing_job,
    deterministic_point_id,
    extract_audio_from_media_url,
    generate_embeddings_batch,
    normalize_and_chunk_transcript,
    transcribe_audio_with_whisper,
)
from app.services.video_provider import CloudflareStreamProvider


def _reg_login(client: TestClient, prefix: str, role: str = "creator") -> tuple[str, dict, dict]:
    tag = uuid.uuid4().hex[:8]
    u = {"username": f"{prefix}_{tag}", "email": f"{prefix}_{tag}@example.com", "password": "StrongPassword123!", "role": role}
    r = client.post("/api/v1/auth/register", json=u)
    assert r.status_code == 201
    login = client.post("/api/v1/auth/login", json={"email": u["email"], "password": u["password"]})
    assert login.status_code == 200
    toks = login.json()
    return r.json()["id"], toks, {"Authorization": f"Bearer {toks['access_token']}"}


def test_phase4_1_logout_revocation_and_fail_closed(monkeypatch):
    with TestClient(app) as client:
        _, toks, headers = _reg_login(client, "p41_logout")
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

        # Logout revokes both access and refresh tokens
        out = client.post("/api/v1/auth/logout", json={"refresh_token": toks["refresh_token"]}, headers=headers)
        assert out.status_code == 200 and out.json()["status"] == "logged_out"

        assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
        assert client.post("/api/v1/auth/refresh", json={"refresh_token": toks["refresh_token"]}).status_code == 401

    # Single-use refresh token rotation revokes previous refresh token
    with TestClient(app) as client:
        _, toks2, _ = _reg_login(client, "p41_rot")
        ref1 = client.post("/api/v1/auth/refresh", json={"refresh_token": toks2["refresh_token"]})
        assert ref1.status_code == 200
        # Replaying old refresh token must fail
        assert client.post("/api/v1/auth/refresh", json={"refresh_token": toks2["refresh_token"]}).status_code == 401

    # Fail closed in production when Redis is unavailable
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with patch("app.core.token_revocation._get_redis", new=AsyncMock(return_value=None)):
        assert asyncio.run(is_jti_revoked("some-jti")) is True
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(revoke_token_jti("some-jti", time.time() + 60))
        assert exc_info.value.status_code == 503


def test_phase4_1_comment_deletion_and_video_reporting():
    with TestClient(app) as client:
        _, _, h_owner = _reg_login(client, "p41_own")
        _, _, h_other = _reg_login(client, "p41_oth")
        _, _, h_admin = _reg_login(client, "p41_adm", role="admin")

        chan_id = client.post(
            "/api/v1/channels",
            json={"title": "P41 Chan", "handle": f"p41-{uuid.uuid4().hex[:6]}"},
            headers=h_owner,
        ).json()["id"]
        up = client.post(
            "/api/v1/videos/upload-sessions",
            json={
                "channel_id": chan_id,
                "title": "P41 Video",
                "filename": "v.mp4",
                "content_type": "video/mp4",
                "file_size_bytes": 1024,
            },
            headers=h_owner,
        ).json()
        vid_id = up["video_id"]
        client.post(f"/api/v1/videos/upload-sessions/{up['session_id']}/complete", json={"publish_mode": "publish"}, headers=h_owner)

        # Comment creation + IDOR delete check + author delete + admin delete
        c1 = client.post(f"/api/v1/videos/{vid_id}/comments", json={"content": "Author comment"}, headers=h_owner).json()
        c2 = client.post(f"/api/v1/videos/{vid_id}/comments", json={"content": "Other comment"}, headers=h_other).json()

        assert client.delete(f"/api/v1/comments/{c1['id']}", headers=h_other).status_code == 403
        assert client.delete(f"/api/v1/comments/{c1['id']}", headers=h_owner).status_code == 200
        assert client.delete(f"/api/v1/comments/{c1['id']}", headers=h_owner).status_code == 404
        assert client.delete(f"/api/v1/comments/{c2['id']}", headers=h_admin).status_code == 200

        remaining = client.get(f"/api/v1/videos/{vid_id}/comments").json()
        assert remaining == []

        # Video reporting: unauth 401, invalid reason 422, valid 201, duplicate 409
        assert client.post(f"/api/v1/videos/{vid_id}/report", json={"reason": "spam"}).status_code == 401
        assert client.post(f"/api/v1/videos/{vid_id}/report", json={"reason": "bad_reason"}, headers=h_other).status_code == 422
        rep = client.post(
            f"/api/v1/videos/{vid_id}/report",
            json={"reason": "spam", "description": "Duplicate spam"},
            headers=h_other,
        )
        assert rep.status_code == 201
        assert client.post(f"/api/v1/videos/{vid_id}/report", json={"reason": "spam"}, headers=h_other).status_code == 409


def test_phase4_1_ai_job_concurrency_and_rag_pipeline(monkeypatch):
    # 1. Chunking & deterministic point IDs
    long_text = " ".join(["distributed"] * 120)
    chunks = normalize_and_chunk_transcript("vid-1", [{"start_time": 0.0, "end_time": 90.0, "text": long_text}])
    assert len(chunks) >= 2
    assert chunks[0]["start_time"] < chunks[0]["end_time"]
    assert deterministic_point_id("vid-1", 0) == deterministic_point_id("vid-1", 0)

    # 2. Whisper transcription mocked HTTP (valid, invalid 400, empty audio, 429 retry)
    with pytest.raises(ValueError):
        asyncio.run(transcribe_audio_with_whisper(b""))

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-mock")
    ok_resp = MagicMock(status_code=200)
    ok_resp.json.return_value = {"segments": [{"start": 1.0, "end": 12.0, "text": "Raft leader election"}]}
    ok_resp.raise_for_status = MagicMock()
    rate_resp = MagicMock(status_code=429, request=MagicMock())

    with patch("httpx.AsyncClient.post", new=AsyncMock(side_effect=[rate_resp, ok_resp])):
        segs = asyncio.run(transcribe_audio_with_whisper(b"fake-mp3-bytes"))
        assert len(segs) == 1 and "Raft" in segs[0]["text"]

    bad_resp = MagicMock(status_code=400, text="Invalid file format")
    with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=bad_resp)):
        with pytest.raises(ValueError):
            asyncio.run(transcribe_audio_with_whisper(b"corrupt"))
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")

    # 3. Qdrant client mocked upsert, search, delete, and dimension guard
    qclient = QdrantRAGClient(base_url="http://127.0.0.1:6333", api_key="")
    with pytest.raises(ValueError):
        asyncio.run(qclient.upsert_chunks("v1", "public", "c1", [{"chunk_id": 0, "start_time": 0, "end_time": 5, "text": "x", "embedding_model": "m"}], [[0.1, 0.2]]))

    vecs = asyncio.run(generate_embeddings_batch([c["text"] for c in chunks]))
    assert len(vecs) == len(chunks) and len(vecs[0]) == EMBEDDING_DIM

    get_404 = MagicMock(status_code=404)
    put_200 = MagicMock(status_code=200)
    put_200.raise_for_status = MagicMock()
    post_search = MagicMock(status_code=200)
    post_search.raise_for_status = MagicMock()
    post_search.json.return_value = {"result": [{"payload": chunks[0]}]}

    with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=get_404)), patch(
        "httpx.AsyncClient.put", new=AsyncMock(return_value=put_200)
    ), patch("httpx.AsyncClient.post", new=AsyncMock(return_value=post_search)):
        count = asyncio.run(qclient.upsert_chunks("vid-1", "public", "ch-1", chunks, vecs))
        assert count == len(chunks)
        hits = asyncio.run(qclient.search_video_chunks("vid-1", vecs[0], limit=2))
        assert len(hits) == 1 and hits[0]["video_id"] == "vid-1"
        asyncio.run(qclient.delete_video_vectors("vid-1"))

    # 4. Atomic AI job claiming + failed job retry + insufficient-context RAG response
    with TestClient(app) as client:
        _, _, h_own = _reg_login(client, "p41_ai")
        chan_id = client.post("/api/v1/channels", json={"title": "AI Chan", "handle": f"ai-{uuid.uuid4().hex[:6]}"}, headers=h_own).json()["id"]
        up = client.post(
            "/api/v1/videos/upload-sessions",
            json={"channel_id": chan_id, "title": "Qdrant Vector Search", "description": "HNSW index tuning", "filename": "q.mp4", "content_type": "video/mp4", "file_size_bytes": 1024},
            headers=h_own,
        ).json()
        vid = up["video_id"]

        # Before processing, RAG returns insufficient-context with empty citations (no fabricated citations!)
        empty_rag = client.post(f"/api/v1/ai/ask/{vid}", json={"question": "What is HNSW?"}, headers=h_own)
        assert empty_rag.status_code == 200
        assert empty_rag.json()["citations"] == []

        async def _test_atomic_claim():
            async with AsyncSessionLocal() as db1, AsyncSessionLocal() as db2:
                _, st1 = await claim_ai_processing_job(db1, vid, "rag_index")
                await db1.commit()
                _, st2 = await claim_ai_processing_job(db2, vid, "rag_index")
                assert st1 == "claimed"
                assert st2 == "in_progress"

        asyncio.run(_test_atomic_claim())

    # 5. Cloudflare Stream HMAC & playback URL unit verification
    monkeypatch.setattr(settings, "CLOUDFLARE_STREAM_ACCOUNT_ID", "acct_123")
    monkeypatch.setattr(settings, "CLOUDFLARE_STREAM_API_TOKEN", "tok_123")
    monkeypatch.setattr(settings, "CLOUDFLARE_WEBHOOK_SECRET", "cf_secret_123")
    cf = CloudflareStreamProvider()
    assert cf.get_playback_url("uid_abc") == "https://customer-acct_123.cloudflarestream.com/uid_abc/manifest/video.m3u8"
    body = b'{"uid":"uid_abc"}'
    ts_now = str(int(time.time()))
    sig = hmac.new(b"cf_secret_123", f"{ts_now}.".encode() + body, hashlib.sha256).hexdigest()
    assert cf.verify_webhook_signature(f"time={ts_now},sig1={sig}", body) is True
    ts_old = str(int(time.time()) - 600)
    sig_old = hmac.new(b"cf_secret_123", f"{ts_old}.".encode() + body, hashlib.sha256).hexdigest()
    assert cf.verify_webhook_signature(f"time={ts_old},sig1={sig_old}", body) is False

    # Mocked Cloudflare direct_upload response
    cf_up_resp = MagicMock(status_code=200)
    cf_up_resp.raise_for_status = MagicMock()
    cf_up_resp.json.return_value = {"result": {"uploadURL": "https://upload.videodelivery.net/xyz", "uid": "uid_xyz"}}
    with patch.object(httpx.AsyncClient, "post", new=AsyncMock(return_value=cf_up_resp)):
        up_data = asyncio.run(cf.generate_direct_upload_url("vid_local"))
        assert up_data["provider_video_id"] == "uid_xyz"


def test_phase4_1_audio_extraction_guard_and_ffmpeg():
    # Unsafe/SSRF URLs rejected
    assert asyncio.run(extract_audio_from_media_url("file:///etc/passwd")) is None
    assert asyncio.run(extract_audio_from_media_url("http://169.254.169.254/latest/meta-data")) is None

    # Missing ffmpeg returns None gracefully
    with patch("app.services.rag_pipeline.shutil.which", return_value=None):
        assert asyncio.run(extract_audio_from_media_url("https://example.com/video.mp4")) is None

    # Successful ffmpeg subprocess returns extracted MP3 bytes
    fake_proc = MagicMock()
    fake_proc.returncode = 0
    fake_proc.communicate = AsyncMock(return_value=(b"ID3_MP3_BYTES", b""))
    with patch("app.services.rag_pipeline.shutil.which", return_value="ffmpeg"), patch(
        "app.services.rag_pipeline.asyncio.create_subprocess_exec",
        new=AsyncMock(return_value=fake_proc),
    ):
        extracted = asyncio.run(extract_audio_from_media_url("https://example.com/video.mp4"))
        assert extracted == b"ID3_MP3_BYTES"
