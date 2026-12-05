"""
Live Phase 4.1 CI Integration Validator.
Runs against REAL PostgreSQL 16, Redis 7, Qdrant, and multiple FastAPI workers.
Secret-gated external providers (Cloudflare Stream, OpenAI, Gemini) are tested live
if configured and explicitly reported as BLOCKED if secrets are absent.
"""
import asyncio
import json
import os
import uuid

import httpx
import websockets

API_W1 = os.environ.get("STAGING_API_1", "http://127.0.0.1:8001")
API_W2 = os.environ.get("STAGING_API_2", "http://127.0.0.1:8002")
QDRANT_URL = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333").rstrip("/")


def _reg_login(base: str, prefix: str, role: str = "creator") -> tuple[str, dict, dict]:
    tag = uuid.uuid4().hex[:8]
    u = {
        "username": f"{prefix}_{tag}",
        "email": f"{prefix}_{tag}@example.com",
        "password": "StrongPassword123!",
        "role": role,
    }
    with httpx.Client(timeout=15.0) as client:
        r = client.post(f"{base}/api/v1/auth/register", json=u)
        assert r.status_code == 201, r.text
        login = client.post(f"{base}/api/v1/auth/login", json={"email": u["email"], "password": u["password"]})
        assert login.status_code == 200, login.text
        toks = login.json()
        return r.json()["id"], toks, {"Authorization": f"Bearer {toks['access_token']}"}


def validate_cross_worker_logout_and_social() -> None:
    _, toks, h1 = _reg_login(API_W1, "live_auth")
    _, _, h2 = _reg_login(API_W1, "live_other")

    with httpx.Client(timeout=15.0) as client:
        # Token issued by W1 must work on W2, then fail on W2 after logout on W1
        assert client.get(f"{API_W2}/api/v1/auth/me", headers=h1).status_code == 200
        out = client.post(f"{API_W1}/api/v1/auth/logout", json={"refresh_token": toks["refresh_token"]}, headers=h1)
        assert out.status_code == 200, out.text
        assert client.get(f"{API_W2}/api/v1/auth/me", headers=h1).status_code == 401
        assert client.post(f"{API_W2}/api/v1/auth/refresh", json={"refresh_token": toks["refresh_token"]}).status_code == 401

        # Comment deletion & video reporting on PostgreSQL 16
        _, _, h_own = _reg_login(API_W1, "live_own")
        chan_id = client.post(
            f"{API_W1}/api/v1/channels",
            json={"title": "LivePGChan", "handle": f"pg-{uuid.uuid4().hex[:6]}"},
            headers=h_own,
        ).json()["id"]
        up = client.post(
            f"{API_W1}/api/v1/videos/upload-sessions",
            json={
                "channel_id": chan_id,
                "title": "PG16 Social Test",
                "filename": "s.mp4",
                "content_type": "video/mp4",
                "file_size_bytes": 1024,
            },
            headers=h_own,
        ).json()
        vid_id = up["video_id"]
        client.post(
            f"{API_W1}/api/v1/videos/upload-sessions/{up['session_id']}/complete",
            json={"publish_mode": "publish"},
            headers=h_own,
        )
        c1 = client.post(f"{API_W1}/api/v1/videos/{vid_id}/comments", json={"content": "Live PG comment"}, headers=h_own).json()
        assert client.delete(f"{API_W2}/api/v1/comments/{c1['id']}", headers=h2).status_code == 403
        assert client.delete(f"{API_W2}/api/v1/comments/{c1['id']}", headers=h_own).status_code == 200
        assert client.get(f"{API_W1}/api/v1/videos/{vid_id}/comments").json() == []

        assert client.post(f"{API_W1}/api/v1/videos/{vid_id}/report", json={"reason": "spam"}, headers=h2).status_code == 201
        assert client.post(f"{API_W2}/api/v1/videos/{vid_id}/report", json={"reason": "spam"}, headers=h2).status_code == 409
    print("[PASS] Cross-worker Redis logout revocation, comment deletion, and video reporting (PG16 + Redis 7)")


def validate_live_qdrant_rag() -> None:
    _, _, h_own = _reg_login(API_W1, "live_qdrant")
    _, _, h_other = _reg_login(API_W1, "live_qother")

    with httpx.Client(timeout=20.0) as client:
        chan_id = client.post(
            f"{API_W1}/api/v1/channels",
            json={"title": "Qdrant Live", "handle": f"qd-{uuid.uuid4().hex[:6]}"},
            headers=h_own,
        ).json()["id"]

        # Public video -> process -> verify Qdrant points -> duplicate idempotency -> RAG -> soft-delete vector cleanup
        up_pub = client.post(
            f"{API_W1}/api/v1/videos/upload-sessions",
            json={
                "channel_id": chan_id,
                "title": "Qdrant HNSW Indexing",
                "description": "Vector similarity search with deterministic UUIDv5 points.",
                "filename": "hnsw.mp4",
                "content_type": "video/mp4",
                "file_size_bytes": 2048,
                "visibility": "public",
            },
            headers=h_own,
        ).json()
        vid_pub = up_pub["video_id"]

        proc1 = client.post(f"{API_W1}/api/v1/ai/process/{vid_pub}", headers=h_own)
        assert proc1.status_code == 200, proc1.text
        p1_data = proc1.json()
        assert p1_data["status"] == "processed"
        assert p1_data["qdrant_indexed"] is True, f"Expected live Qdrant indexing, got: {p1_data}"

        # Verify points in live Qdrant container
        q_count_1 = client.post(
            f"{QDRANT_URL}/collections/techroom_transcripts/points/count",
            json={"filter": {"must": [{"key": "video_id", "match": {"value": vid_pub}}]}, "exact": True},
        )
        assert q_count_1.status_code == 200, q_count_1.text
        count_before = q_count_1.json()["result"]["count"]
        assert count_before >= 1, f"Expected Qdrant points >= 1, got {count_before}"

        # Duplicate processing must be idempotent and NOT add duplicate points
        proc2 = client.post(f"{API_W2}/api/v1/ai/process/{vid_pub}", headers=h_own)
        assert proc2.status_code == 200 and proc2.json()["deduplicated"] is True
        q_count_2 = client.post(
            f"{QDRANT_URL}/collections/techroom_transcripts/points/count",
            json={"filter": {"must": [{"key": "video_id", "match": {"value": vid_pub}}]}, "exact": True},
        )
        assert q_count_2.json()["result"]["count"] == count_before

        # Grounded RAG query returns citations matching real video_id & timestamps
        ask = client.post(
            f"{API_W2}/api/v1/ai/ask/{vid_pub}",
            json={"question": "How does HNSW indexing work?"},
            headers=h_other,
        )
        assert ask.status_code == 200, ask.text
        qa = ask.json()
        assert len(qa["citations"]) >= 1
        assert qa["citations"][0]["video_id"] == vid_pub
        assert qa["citations"][0]["start_time"] < qa["citations"][0]["end_time"]

        # Private video authorization
        up_priv = client.post(
            f"{API_W1}/api/v1/videos/upload-sessions",
            json={
                "channel_id": chan_id,
                "title": "Private Qdrant Video",
                "filename": "priv.mp4",
                "content_type": "video/mp4",
                "file_size_bytes": 1024,
                "visibility": "private",
            },
            headers=h_own,
        ).json()
        vid_priv = up_priv["video_id"]
        assert client.post(f"{API_W1}/api/v1/ai/ask/{vid_priv}", json={"question": "Test"}, headers=h_other).status_code == 403

        # Soft-delete must remove vectors from Qdrant
        assert client.delete(f"{API_W1}/api/v1/videos/{vid_pub}", headers=h_own).status_code == 200
        q_after_del = client.post(
            f"{QDRANT_URL}/collections/techroom_transcripts/points/count",
            json={"filter": {"must": [{"key": "video_id", "match": {"value": vid_pub}}]}, "exact": True},
        )
        assert q_after_del.json()["result"]["count"] == 0, "Vectors were not deleted on soft-delete"
    print("[PASS] Live Qdrant collection, deterministic upsert, dedup, filtered RAG, authZ, and vector deletion")


async def validate_optional_external_providers() -> dict:
    status = {}

    # 1. Cloudflare Stream
    cf_acct = os.environ.get("CLOUDFLARE_STREAM_ACCOUNT_ID", "")
    cf_tok = os.environ.get("CLOUDFLARE_STREAM_API_TOKEN", "")
    if cf_acct and cf_tok:
        from app.services.video_provider import CloudflareStreamProvider

        cf = CloudflareStreamProvider()
        res = await cf.generate_direct_upload_url(f"ci_test_{uuid.uuid4().hex[:6]}", max_duration_seconds=60)
        assert "upload_url" in res and "provider_video_id" in res
        status["cloudflare_stream"] = "PASSED"
    else:
        status["cloudflare_stream"] = "BLOCKED (missing CLOUDFLARE_STREAM_ACCOUNT_ID / CLOUDFLARE_STREAM_API_TOKEN)"

    # 2. OpenAI (Whisper + Embeddings)
    if os.environ.get("OPENAI_API_KEY"):
        from app.services.rag_pipeline import EMBEDDING_DIM, generate_embeddings_batch

        vecs = await generate_embeddings_batch(["TechRoom live embedding validation"])
        assert len(vecs) == 1 and len(vecs[0]) == EMBEDDING_DIM
        status["openai_embeddings"] = "PASSED"
    else:
        status["openai_embeddings"] = "BLOCKED (missing OPENAI_API_KEY)"

    # 3. Gemini
    if os.environ.get("GEMINI_API_KEY"):
        from app.services.llm_gateway import LLMGateway

        gw = LLMGateway()
        res = await gw.execute("scope_guard", "Classify developer video.", "Building Redis queues in Python")
        assert "result" in res
        status["gemini_llm"] = "PASSED"
    else:
        status["gemini_llm"] = "BLOCKED (missing GEMINI_API_KEY)"

    print("EXTERNAL_PROVIDERS_STATUS:", json.dumps(status, indent=2))
    return status


async def validate_concurrent_multi_user_and_rooms() -> None:
    """Phase 3: Concurrent uploads, simultaneous AI processing, and multi-user room sync/reconnect."""
    _, _, h_owner = _reg_login(API_W1, "mu_own")
    _, _, h_u2 = _reg_login(API_W1, "mu_u2")
    _, _, h_outsider = _reg_login(API_W1, "mu_out")

    async with httpx.AsyncClient(timeout=20.0) as client:
        chan_r = await client.post(
            f"{API_W1}/api/v1/channels",
            json={"title": "MultiUserChan", "handle": f"mu-{uuid.uuid4().hex[:6]}"},
            headers=h_owner,
        )
        assert chan_r.status_code == 201
        chan_id = chan_r.json()["id"]

        # Concurrent video upload sessions
        async def _create_up(idx: int):
            r = await client.post(
                f"{API_W1}/api/v1/videos/upload-sessions",
                json={
                    "channel_id": chan_id,
                    "title": f"Concurrent Video {idx}",
                    "description": "Concurrency & Raft",
                    "filename": f"c{idx}.mp4",
                    "content_type": "video/mp4",
                    "file_size_bytes": 2048,
                    "visibility": "public",
                },
                headers=h_owner,
            )
            assert r.status_code == 201, r.text
            return r.json()["video_id"]

        vids = await asyncio.gather(*[_create_up(i) for i in range(3)])

        # Simultaneous AI processing calls on the same video -> atomic claim prevents duplicate/500
        r_a, r_b = await asyncio.gather(
            client.post(f"{API_W1}/api/v1/ai/process/{vids[0]}", headers=h_owner),
            client.post(f"{API_W2}/api/v1/ai/process/{vids[0]}", headers=h_owner),
        )
        assert r_a.status_code == 200 and r_b.status_code == 200
        statuses = {r_a.json()["status"], r_b.json()["status"]}
        assert "processed" in statuses or statuses == {"already_processed"}

        # Verify DB has exactly 1 VideoProcessingJob row for (vids[0], 'rag_index') and test failed-job retry
        from sqlalchemy import select

        from app.core.database import AsyncSessionLocal
        from app.models.video import VideoProcessingJob

        async with AsyncSessionLocal() as db:
            jobs = (
                await db.execute(
                    select(VideoProcessingJob).where(
                        VideoProcessingJob.video_id == vids[0],
                        VideoProcessingJob.job_type == "rag_index",
                    )
                )
            ).scalars().all()
            assert len(jobs) == 1 and jobs[0].status == "completed", f"Expected 1 completed job, got {jobs}"

            # Insert failed job on vids[1] and verify retry increments attempts -> 2 and completes
            db.add(VideoProcessingJob(video_id=vids[1], job_type="rag_index", status="failed", attempts=1, error_message="simulated"))
            await db.commit()

        retry_r = await client.post(f"{API_W1}/api/v1/ai/process/{vids[1]}", headers=h_owner)
        assert retry_r.status_code == 200 and retry_r.json()["status"] == "processed"
        async with AsyncSessionLocal() as db:
            retried = (
                await db.execute(
                    select(VideoProcessingJob).where(
                        VideoProcessingJob.video_id == vids[1],
                        VideoProcessingJob.job_type == "rag_index",
                    )
                )
            ).scalar_one()
            assert retried.status == "completed" and retried.attempts == 2, f"Expected attempts=2, got {retried.attempts}"

        # Multi-user Engineering Room across W1 & W2 + disconnect/reconnect
        room_r = await client.post(
            f"{API_W1}/api/v1/engineering/rooms",
            json={"title": "Multi-User Room", "topic": "PubSub", "visibility": "public"},
            headers=h_owner,
        )
        assert room_r.status_code == 201
        room_id = room_r.json()["id"]

        t1 = (await client.post(f"{API_W1}/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=h_owner)).json()["ticket"]
        t2 = (await client.post(f"{API_W2}/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=h_u2)).json()["ticket"]

        ws1_url = API_W1.replace("http://", "ws://") + f"/api/v1/engineering/rooms/{room_id}/ws?ticket={t1}"
        ws2_url = API_W2.replace("http://", "ws://") + f"/api/v1/engineering/rooms/{room_id}/ws?ticket={t2}"

        async with websockets.connect(ws1_url, open_timeout=5.0) as ws1:
            await asyncio.wait_for(ws1.recv(), timeout=5.0)
            async with websockets.connect(ws2_url, open_timeout=5.0) as ws2:
                await asyncio.wait_for(ws2.recv(), timeout=5.0)
                await ws1.send(json.dumps({"type": "chat", "text": "sync_check_1"}))
                got = False
                for _ in range(5):
                    m = json.loads(await asyncio.wait_for(ws2.recv(), timeout=5.0))
                    if m.get("type") == "chat" and m.get("text") == "sync_check_1":
                        got = True
                        break
                assert got, "Multi-user WS sync failed"

        # Reconnect user 2 with a fresh ticket
        t2_re = (await client.post(f"{API_W2}/api/v1/engineering/rooms/{room_id}/ws-ticket", headers=h_u2)).json()["ticket"]
        async with websockets.connect(
            API_W2.replace("http://", "ws://") + f"/api/v1/engineering/rooms/{room_id}/ws?ticket={t2_re}",
            open_timeout=5.0,
        ) as ws2_re:
            pres = json.loads(await asyncio.wait_for(ws2_re.recv(), timeout=5.0))
            assert pres["type"] == "presence"

        # Private room unauthorized access check
        priv_r = await client.post(
            f"{API_W1}/api/v1/engineering/rooms",
            json={"title": "Private Multi-User", "topic": "AuthZ", "visibility": "private"},
            headers=h_owner,
        )
        assert (
            await client.post(f"{API_W1}/api/v1/engineering/rooms/{priv_r.json()['id']}/ws-ticket", headers=h_outsider)
        ).status_code == 403

    print("[PASS] Concurrent uploads, simultaneous AI jobs, multi-user WS sync, and reconnect")


if __name__ == "__main__":
    validate_cross_worker_logout_and_social()
    validate_live_qdrant_rag()
    asyncio.run(validate_concurrent_multi_user_and_rooms())
    asyncio.run(validate_optional_external_providers())
    print("PHASE_4_1_LIVE_CI_OK")
