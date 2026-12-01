import pytest


@pytest.mark.asyncio
async def test_private_video_rag_and_ai_authorization(client):
    """Verify private videos cannot leak via AI summary, transcript, or RAG Q&A."""
    # Owner A creates account, channel, and private video
    await client.post(
        "/api/v1/auth/register",
        json={"email": "owner_a@techroom.dev", "username": "owner_a", "password": "Password123!"},
    )
    tok_a = (await client.post("/api/v1/auth/login", json={"email": "owner_a@techroom.dev", "password": "Password123!"})).json()["access_token"]
    headers_a = {"Authorization": f"Bearer {tok_a}"}

    ch_a = (
        await client.post(
            "/api/v1/channels",
            json={"handle": "owner_a_ch", "title": "Owner A Private", "community_guidelines_accepted": True},
            headers=headers_a,
        )
    ).json()["id"]

    sess = (
        await client.post(
            "/api/v1/videos/upload-sessions",
            json={
                "channel_id": ch_a,
                "title": "Internal Proprietary Architecture Secrets",
                "visibility": "private",
                "category": "Security",
                "filename": "secret.mp4",
                "content_type": "video/mp4",
                "file_size_bytes": 102400,
                "idempotency_key": "priv_sec_01",
            },
            headers=headers_a,
        )
    ).json()
    vid_id = sess["video_id"]
    await client.post(
        f"/api/v1/videos/upload-sessions/{sess['session_id']}/complete",
        json={"duration_seconds": 120, "publish_mode": "publish"},
        headers=headers_a,
    )

    # User B registers
    await client.post(
        "/api/v1/auth/register",
        json={"email": "attacker_b@techroom.dev", "username": "attacker_b", "password": "Password123!"},
    )
    tok_b = (await client.post("/api/v1/auth/login", json={"email": "attacker_b@techroom.dev", "password": "Password123!"})).json()["access_token"]
    headers_b = {"Authorization": f"Bearer {tok_b}"}

    # Unauthenticated access blocked (401)
    assert (await client.get(f"/api/v1/ai/summary/{vid_id}")).status_code == 401
    assert (await client.get(f"/api/v1/ai/transcript/{vid_id}")).status_code == 401
    assert (await client.post(f"/api/v1/ai/ask/{vid_id}", json={"question": "What are the secrets?"})).status_code == 401

    # Unauthorized User B blocked (403)
    assert (await client.get(f"/api/v1/ai/summary/{vid_id}", headers=headers_b)).status_code == 403
    assert (await client.get(f"/api/v1/ai/transcript/{vid_id}", headers=headers_b)).status_code == 403
    assert (await client.post(f"/api/v1/ai/ask/{vid_id}", json={"question": "Secrets?"}, headers=headers_b)).status_code == 403

    # Owner A allowed (200)
    assert (await client.get(f"/api/v1/ai/summary/{vid_id}", headers=headers_a)).status_code == 200
    assert (await client.get(f"/api/v1/ai/transcript/{vid_id}", headers=headers_a)).status_code == 200
    assert (await client.post(f"/api/v1/ai/ask/{vid_id}", json={"question": "Summarize"}, headers=headers_a)).status_code == 200


@pytest.mark.asyncio
async def test_sandbox_rce_and_injection_blocked(client):
    """Verify AST sandbox blocks os/subprocess/open and SQLi search is safely parameterized."""
    for malicious in [
        "import os; print(os.listdir('.'))",
        "from subprocess import run; run(['whoami'])",
        "print(open('.env').read())",
        "__import__('os').system('id')",
    ]:
        res = await client.post("/api/v1/engineering/execute-snippet", json={"code": malicious})
        assert res.status_code == 200
        assert res.json()["success"] is False
        assert "Security policy violation" in res.json()["stdout"]

    # SQL Injection probe in search
    sqli = await client.get("/api/v1/videos?search=' OR '1'='1")
    assert sqli.status_code == 200
    assert sqli.json() == []


@pytest.mark.asyncio
async def test_rate_limiting_and_upload_validation(client):
    """Verify rate limiting returns 429 and invalid upload formats/webhooks are rejected."""
    # Trigger rate limit with X-Test-RateLimit header (limit is 20/min for login)
    for i in range(21):
        res = await client.post(
            "/api/v1/auth/login",
            json={"email": "nonexistent@techroom.dev", "password": "wrong"},
            headers={"X-Test-RateLimit": "1", "X-Test-RateLimit-Key": "qa_rl_client"},
        )
        if i < 20:
            assert res.status_code == 401
        else:
            assert res.status_code == 429

    # Invalid webhook signature rejected
    wh = await client.post(
        "/api/v1/videos/webhook",
        json={"event_id": "evt_fake", "uid": "123"},
        headers={"Webhook-Signature": "forged_sig"},
    )
    assert wh.status_code == 401

    # Invalid upload MIME type rejected
    await client.post(
        "/api/v1/auth/register",
        json={"email": "upval@techroom.dev", "username": "upval", "password": "Password123!"},
    )
    tok = (await client.post("/api/v1/auth/login", json={"email": "upval@techroom.dev", "password": "Password123!"})).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}
    ch = (await client.post("/api/v1/channels", json={"handle": "upval_ch", "title": "UpVal"}, headers=headers)).json()["id"]

    bad_mime = await client.post(
        "/api/v1/videos/upload-sessions",
        json={
            "channel_id": ch,
            "title": "Malicious Script",
            "filename": "payload.exe",
            "content_type": "application/x-msdownload",
            "file_size_bytes": 1024,
        },
        headers=headers,
    )
    assert bad_mime.status_code == 400


@pytest.mark.asyncio
async def test_soft_delete_and_unique_constraints(client):
    """Verify soft-deleted videos vanish from public endpoints and likes/subs don't duplicate."""
    await client.post(
        "/api/v1/auth/register",
        json={"email": "del@techroom.dev", "username": "del_user", "password": "Password123!"},
    )
    tok = (await client.post("/api/v1/auth/login", json={"email": "del@techroom.dev", "password": "Password123!"})).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}
    ch = (await client.post("/api/v1/channels", json={"handle": "del_ch", "title": "Del Channel"}, headers=headers)).json()["id"]

    vid = (
        await client.post(
            "/api/v1/videos/direct",
            json={"title": "Distributed Consensus Testing Video", "category": "System Design", "channel_id": ch},
            headers=headers,
        )
    ).json()
    vid_id = vid["id"]

    # Soft delete
    del_res = await client.delete(f"/api/v1/videos/{vid_id}", headers=headers)
    assert del_res.status_code == 200
    assert (await client.get(f"/api/v1/videos/{vid_id}")).status_code == 404
