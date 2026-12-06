import pytest
from sqlalchemy import select

from app.models.ai import TranscriptChunk
from app.models.user import User, UserProfile
from app.models.video import Video


async def _register_and_login(client, email: str, username: str, role: str = "viewer") -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "username": username, "password": "StrongPassword123!", "role": role},
    )
    assert reg.status_code == 201
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": "StrongPassword123!"})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.mark.asyncio
async def test_ai_quiz_generation_and_private_video_auth(client, db_session):
    creator_headers = await _register_and_login(client, "quiz_creator@techroom.dev", "quiz_creator", role="creator")
    viewer_headers = await _register_and_login(client, "quiz_viewer@techroom.dev", "quiz_viewer", role="viewer")

    ch_res = await client.post(
        "/api/v1/channels",
        json={"title": "Quiz Lab", "handle": "quiz-lab", "description": "Architecture tests"},
        headers=creator_headers,
    )
    assert ch_res.status_code == 201
    channel_id = ch_res.json()["id"]

    vid_res = await client.post(
        "/api/v1/videos/direct",
        json={
            "channel_id": channel_id,
            "title": "Transactional Outbox Deep Dive",
            "description": "Reliable event dispatch with PostgreSQL and Celery",
            "category": "Distributed Systems",
            "tags": "postgres,celery",
        },
        headers=creator_headers,
    )
    assert vid_res.status_code == 201
    video_id = vid_res.json()["id"]

    video_row = (await db_session.execute(select(Video).where(Video.id == video_id))).scalar_one()
    video_row.visibility = "private"
    db_session.add(
        TranscriptChunk(
            video_id=video_id,
            start_time=15.0,
            end_time=95.0,
            text="The transactional outbox pattern commits state and events together in PostgreSQL.",
        )
    )
    await db_session.commit()

    # Unauthorized viewer cannot generate quiz for private video
    forbidden_res = await client.post(f"/api/v1/ai/quiz/{video_id}", headers=viewer_headers)
    assert forbidden_res.status_code == 403

    # Creator can generate grounded quiz with clamped timestamps
    quiz_res = await client.post(f"/api/v1/ai/quiz/{video_id}", headers=creator_headers)
    assert quiz_res.status_code == 200
    body = quiz_res.json()
    assert body["video_id"] == video_id
    assert len(body["questions"]) >= 1
    for q in body["questions"]:
        assert len(q["options"]) >= 2
        assert 0 <= q["correct_index"] < len(q["options"])
        assert 15.0 <= q["timestamp_seconds"] <= 95.0


@pytest.mark.asyncio
async def test_personalized_video_recommendations(client, db_session):
    creator_headers = await _register_and_login(client, "rec_creator@techroom.dev", "rec_creator", role="creator")
    viewer_headers = await _register_and_login(client, "rec_viewer@techroom.dev", "rec_viewer", role="viewer")

    ch_res = await client.post(
        "/api/v1/channels",
        json={"title": "Recs Channel", "handle": "recs-channel", "description": "Engineering"},
        headers=creator_headers,
    )
    assert ch_res.status_code == 201
    channel_id = ch_res.json()["id"]

    v1 = await client.post(
        "/api/v1/videos/direct",
        json={
            "channel_id": channel_id,
            "title": "CSS Grid Crash Course",
            "description": "Frontend layout patterns",
            "category": "Frontend",
            "tags": "css",
        },
        headers=creator_headers,
    )
    v2 = await client.post(
        "/api/v1/videos/direct",
        json={
            "channel_id": channel_id,
            "title": "Zero-Copy Rust eBPF Packet Filter",
            "description": "Kernel networking with Rust and eBPF",
            "category": "Systems",
            "tags": "rust,ebpf",
        },
        headers=creator_headers,
    )
    v_priv = await client.post(
        "/api/v1/videos/direct",
        json={
            "channel_id": channel_id,
            "title": "Secret Internal Architecture",
            "description": "Private draft",
            "category": "Systems",
            "tags": "rust",
        },
        headers=creator_headers,
    )
    assert v1.status_code == 201 and v2.status_code == 201 and v_priv.status_code == 201
    v1_id, v2_id, v_priv_id = v1.json()["id"], v2.json()["id"], v_priv.json()["id"]

    for vid, views, vis in [(v1_id, 5_000_000, "public"), (v2_id, 4_000_000, "public"), (v_priv_id, 9_999_999, "private")]:
        row = (await db_session.execute(select(Video).where(Video.id == vid))).scalar_one()
        row.status = "ready"
        row.views_count = views
        row.visibility = vis
    viewer = (await db_session.execute(select(User).where(User.username == "rec_viewer"))).scalar_one()
    profile = (await db_session.execute(select(UserProfile).where(UserProfile.user_id == viewer.id))).scalar_one_or_none()
    if profile:
        profile.expertise = ["rust", "ebpf", "systems"]
    else:
        db_session.add(UserProfile(user_id=viewer.id, expertise=["rust", "ebpf", "systems"]))
    await db_session.commit()

    # Anonymous gets popularity order (v1 first, private excluded)
    anon_res = await client.get("/api/v1/videos/recommendations")
    assert anon_res.status_code == 200
    anon_ids = [item["id"] for item in anon_res.json()]
    assert v_priv_id not in anon_ids
    assert anon_ids.index(v1_id) < anon_ids.index(v2_id)

    # Authenticated viewer gets Rust/eBPF video ranked above CSS Grid
    auth_res = await client.get("/api/v1/videos/recommendations", headers=viewer_headers)
    assert auth_res.status_code == 200
    auth_ids = [item["id"] for item in auth_res.json()]
    assert v_priv_id not in auth_ids
    assert auth_ids.index(v2_id) < auth_ids.index(v1_id)
