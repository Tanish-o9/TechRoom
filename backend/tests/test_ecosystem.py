import pytest


@pytest.mark.asyncio
async def test_complete_creator_onboarding_and_viewer_journey(client):
    """
    End-to-end integration test:
    Visitor -> Signup (VIEWER) -> Email Verification -> Watch Video ->
    Channel Creation Wizard -> Creator Studio -> Upload Session -> Complete ->
    Public Channel Page -> Second User Watches & Subscribes.
    """
    # 1. Signup as Viewer
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "alice@techroom.dev", "username": "alice_eng", "password": "Password123!"},
    )
    assert reg.status_code == 201
    reg_data = reg.json()
    assert reg_data["role"] == "viewer"
    assert reg_data["email_verified"] is False
    ver_token = reg_data["verification_token"]

    # Duplicate registration rejected
    dup_reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "alice@techroom.dev", "username": "alice_eng2", "password": "Password123!"},
    )
    assert dup_reg.status_code == 409

    # 2. Verify email
    ver = await client.post("/api/v1/auth/verify-email", json={"token": ver_token})
    assert ver.status_code == 200
    assert ver.json()["email_verified"] is True

    # 3. Login & Update Profile
    login = await client.post("/api/v1/auth/login", json={"email": "alice@techroom.dev", "password": "Password123!"})
    assert login.status_code == 200
    alice_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    prof = await client.put(
        "/api/v1/auth/profile",
        json={"display_name": "Alice Systems", "bio": "Distributed Systems Engineer"},
        headers=alice_headers,
    )
    assert prof.status_code == 200
    assert prof.json()["has_channel"] is False

    # 4. Watch existing public videos without needing a channel
    feed = await client.get("/api/v1/videos")
    assert feed.status_code == 200
    assert len(feed.json()) >= 1

    # 5. Create Channel via 4-step Wizard payload
    chan = await client.post(
        "/api/v1/channels",
        json={
            "handle": "alice_systems",
            "title": "Alice Systems Lab",
            "description": "Deep dives on Raft, eBPF, and Async Python.",
            "category": "System Design",
            "creator_display_name": "Alice Systems",
            "expertise": ["Raft", "Python", "eBPF"],
            "default_visibility": "public",
            "language": "en",
            "allow_comments": True,
            "community_guidelines_accepted": True,
        },
        headers=alice_headers,
    )
    assert chan.status_code == 201
    channel_id = chan.json()["id"]

    # Duplicate channel handle rejected
    dup_chan = await client.post(
        "/api/v1/channels",
        json={"handle": "alice_systems", "title": "Another Lab", "community_guidelines_accepted": True},
        headers=alice_headers,
    )
    assert dup_chan.status_code == 409

    # User now has creator role while keeping viewer capabilities
    me = await client.get("/api/v1/auth/me", headers=alice_headers)
    assert me.json()["role"] == "creator"

    # 6. Upload Session with idempotency key & SHA-256 hash
    sha = "a" * 64
    up_payload = {
        "channel_id": channel_id,
        "title": "Implementing Raft Leader Election in Python",
        "description": "Production consensus state machine walkthrough.",
        "visibility": "public",
        "category": "System Design",
        "filename": "raft_election.mp4",
        "content_type": "video/mp4",
        "file_size_bytes": 1024 * 1024 * 25,
        "sha256_hash": sha,
        "idempotency_key": "idem_raft_001",
    }
    sess = await client.post("/api/v1/videos/upload-sessions", json=up_payload, headers=alice_headers)
    assert sess.status_code == 201
    session_id = sess.json()["session_id"]
    video_id = sess.json()["video_id"]
    assert sess.json()["duplicate_signals"] == []

    # Repeated idempotent upload session returns same session
    sess_dup = await client.post("/api/v1/videos/upload-sessions", json=up_payload, headers=alice_headers)
    assert sess_dup.status_code == 201
    assert sess_dup.json()["deduplicated"] is True
    assert sess_dup.json()["session_id"] == session_id

    # 7. Complete Upload & Publish
    comp = await client.post(
        f"/api/v1/videos/upload-sessions/{session_id}/complete",
        json={"duration_seconds": 620, "publish_mode": "publish"},
        headers=alice_headers,
    )
    assert comp.status_code == 200
    assert comp.json()["video"]["status"] == "ready"

    # 8. Creator Studio reflects real counts
    studio = await client.get("/api/v1/videos/studio/my-videos", headers=alice_headers)
    assert studio.status_code == 200
    assert studio.json()["analytics"]["published_count"] == 1

    # 9. Second User Registers as Viewer, Watches Video & Subscribes on Public Channel Page
    bob_reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "bob@techroom.dev", "username": "bob_viewer", "password": "Password123!"},
    )
    assert bob_reg.status_code == 201
    bob_login = await client.post("/api/v1/auth/login", json={"email": "bob@techroom.dev", "password": "Password123!"})
    bob_headers = {"Authorization": f"Bearer {bob_login.json()['access_token']}"}

    # Unauthorized upload by Bob to Alice's channel must fail (403)
    unauth_up = await client.post(
        "/api/v1/videos/upload-sessions",
        json={**up_payload, "idempotency_key": "bob_unauth_01"},
        headers=bob_headers,
    )
    assert unauth_up.status_code == 403

    # Unauthorized channel update by Bob must fail (403)
    unauth_chan = await client.put(
        f"/api/v1/channels/{channel_id}",
        json={"title": "Hacked Channel"},
        headers=bob_headers,
    )
    assert unauth_chan.status_code == 403

    # Bob views Alice's public channel page
    pub_chan = await client.get("/api/v1/channels/alice_systems", headers=bob_headers)
    assert pub_chan.status_code == 200
    assert pub_chan.json()["published_videos_count"] == 1
    assert pub_chan.json()["videos"][0]["id"] == video_id

    # Bob subscribes (unique relationship)
    sub1 = await client.post(f"/api/v1/channels/{channel_id}/subscribe", headers=bob_headers)
    assert sub1.status_code == 200
    assert sub1.json()["subscribed"] is True
    assert sub1.json()["subscribers_count"] == 1

    # Bob creates a playlist and adds Alice's video (unique playlist-video)
    pl = await client.post(
        "/api/v1/playlists",
        json={"title": "Consensus Study List", "visibility": "public"},
        headers=bob_headers,
    )
    assert pl.status_code == 201
    pl_id = pl.json()["id"]

    add_pv = await client.post(f"/api/v1/playlists/{pl_id}/videos?video_id={video_id}", headers=bob_headers)
    assert add_pv.status_code == 201
    assert add_pv.json()["status"] == "added"

    add_pv_dup = await client.post(f"/api/v1/playlists/{pl_id}/videos?video_id={video_id}", headers=bob_headers)
    assert add_pv_dup.status_code == 201
    assert add_pv_dup.json()["status"] == "already_in_playlist"

    # 10. Duplicate Video Detection: uploading same SHA-256 hash flags moderation signal without auto-rejecting
    bob_chan = await client.post(
        "/api/v1/channels",
        json={"handle": "bob_lab", "title": "Bob Lab", "community_guidelines_accepted": True},
        headers=bob_headers,
    )
    assert bob_chan.status_code == 201
    bob_cid = bob_chan.json()["id"]

    dup_vid = await client.post(
        "/api/v1/videos/upload-sessions",
        json={
            "channel_id": bob_cid,
            "title": "Completely Different Title",
            "filename": "reupload.mp4",
            "content_type": "video/mp4",
            "file_size_bytes": 1024 * 1024 * 25,
            "sha256_hash": sha,
            "idempotency_key": "bob_dup_sha_01",
        },
        headers=bob_headers,
    )
    assert dup_vid.status_code == 201
    signals = dup_vid.json()["duplicate_signals"]
    assert len(signals) == 1
    assert signals[0]["signal_type"] == "exact_sha256_match"
    assert signals[0]["matched_video_id"] == video_id
