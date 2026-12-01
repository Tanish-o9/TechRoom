import uuid
from datetime import UTC, datetime, timedelta

from starlette.testclient import TestClient

from app.core.security import create_access_token
from app.main import app


def _unique_user(prefix: str) -> dict:
    tag = uuid.uuid4().hex[:8]
    return {
        "username": f"{prefix}_{tag}",
        "email": f"{prefix}_{tag}@example.com",
        "password": "StrongPassword123!",
    }


def test_phase4_auth_complete_lifecycle():
    """2.1 Authentication workflow: register, verify email, login, invalid creds, expired token, refresh, reset."""
    u = _unique_user("p4auth")
    with TestClient(app) as client:
        # 1. Register
        reg = client.post("/api/v1/auth/register", json=u)
        assert reg.status_code == 201
        ver_token = reg.json()["verification_token"]
        assert ver_token

        # 2. Verify email
        ver = client.post("/api/v1/auth/verify-email", json={"token": ver_token})
        assert ver.status_code == 200
        assert ver.json()["email_verified"] is True

        # 3. Invalid credentials -> 401
        bad_login = client.post(
            "/api/v1/auth/login",
            json={"email": u["email"], "password": "WrongPassword!"},
        )
        assert bad_login.status_code == 401

        # 4. Login
        login = client.post(
            "/api/v1/auth/login",
            json={"email": u["email"], "password": u["password"]},
        )
        assert login.status_code == 200
        tokens = login.json()
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}

        # 5. Protected access
        me = client.get("/api/v1/auth/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["email_verified"] is True
        uid = me.json()["id"]

        # 6. Unauthorized without token -> 401
        assert client.get("/api/v1/auth/me").status_code == 401

        # 7. Expired access token -> 401
        expired = create_access_token(subject=uid, role="VIEWER", expires_delta=timedelta(seconds=-30))
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

        # 8. Refresh token rotation
        ref = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert ref.status_code == 200
        assert "access_token" in ref.json()

        # 9. Forgot & Reset password
        fp = client.post("/api/v1/auth/forgot-password", json={"email": u["email"]})
        assert fp.status_code == 200
        reset_tok = fp.json().get("reset_token")
        assert reset_tok
        new_pw = "NewStrongPassword456!"
        rp = client.post("/api/v1/auth/reset-password", json={"token": reset_tok, "new_password": new_pw})
        assert rp.status_code == 200

        # Old password rejected, new password accepted
        assert client.post("/api/v1/auth/login", json={"email": u["email"], "password": u["password"]}).status_code == 401
        assert client.post("/api/v1/auth/login", json={"email": u["email"], "password": new_pw}).status_code == 200


def test_phase4_video_studio_viewer_and_ai_lifecycle():
    """2.2, 2.3, 2.4, 2.5: Creator Studio, upload recovery, webhook dedup, viewer actions, playlists, AI RAG."""
    creator = _unique_user("p4creator")
    viewer = _unique_user("p4viewer")

    with TestClient(app) as client:
        client.post("/api/v1/auth/register", json=creator)
        client.post("/api/v1/auth/register", json=viewer)
        c_tok = client.post("/api/v1/auth/login", json={"email": creator["email"], "password": creator["password"]}).json()["access_token"]
        v_tok = client.post("/api/v1/auth/login", json={"email": viewer["email"], "password": viewer["password"]}).json()["access_token"]
        ch = {"Authorization": f"Bearer {c_tok}"}
        vh = {"Authorization": f"Bearer {v_tok}"}

        # Create channel
        handle = f"ch-{uuid.uuid4().hex[:8]}"
        chan_res = client.post(
            "/api/v1/channels",
            json={"title": "Phase4 Studio", "handle": handle, "description": "Systems engineering"},
            headers=ch,
        )
        assert chan_res.status_code == 201
        channel_id = chan_res.json()["id"]

        # Reject unsupported format (400) and >5GB file (413)
        bad_fmt = client.post(
            "/api/v1/videos/upload-sessions",
            json={
                "channel_id": channel_id,
                "title": "Invalid EXE",
                "filename": "malware.exe",
                "content_type": "application/x-msdownload",
                "file_size_bytes": 1024,
            },
            headers=ch,
        )
        assert bad_fmt.status_code == 400

        too_big = client.post(
            "/api/v1/videos/upload-sessions",
            json={
                "channel_id": channel_id,
                "title": "Huge Video",
                "filename": "huge.mp4",
                "content_type": "video/mp4",
                "file_size_bytes": 6 * 1024 * 1024 * 1024,
            },
            headers=ch,
        )
        assert too_big.status_code == 413

        # Unauthorized channel upload rejected (403)
        unauth_up = client.post(
            "/api/v1/videos/upload-sessions",
            json={
                "channel_id": channel_id,
                "title": "Hijack",
                "filename": "v.mp4",
                "content_type": "video/mp4",
                "file_size_bytes": 2048,
            },
            headers=vh,
        )
        assert unauth_up.status_code == 403

        # Interrupted upload recovery via idempotency_key
        idem = f"idem-{uuid.uuid4().hex[:8]}"
        up_payload = {
            "channel_id": channel_id,
            "title": "Distributed Consensus Deep Dive",
            "description": "Raft and Paxos internals",
            "filename": "raft.mp4",
            "content_type": "video/mp4",
            "file_size_bytes": 10_000_000,
            "visibility": "public",
            "idempotency_key": idem,
        }
        s1 = client.post("/api/v1/videos/upload-sessions", json=up_payload, headers=ch)
        s2 = client.post("/api/v1/videos/upload-sessions", json=up_payload, headers=ch)
        assert s1.status_code == 201 and s2.status_code == 201
        assert s1.json()["session_id"] == s2.json()["session_id"]
        assert s2.json()["deduplicated"] is True
        session_id = s1.json()["session_id"]
        video_id = s1.json()["video_id"]

        # Complete as draft, edit metadata, schedule, then publish
        comp = client.post(
            f"/api/v1/videos/upload-sessions/{session_id}/complete",
            json={"publish_mode": "draft", "duration_seconds": 420},
            headers=ch,
        )
        assert comp.status_code == 200
        assert comp.json()["video"]["status"] == "draft"

        sched_at = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        sched = client.post(
            f"/api/v1/videos/upload-sessions/{session_id}/complete",
            json={"publish_mode": "schedule", "scheduled_publish_at": sched_at},
            headers=ch,
        )
        assert sched.status_code == 200 and sched.json()["video"]["status"] == "scheduled"

        patch = client.patch(
            f"/api/v1/videos/{video_id}",
            json={"title": "Distributed Consensus v2", "visibility": "public"},
            headers=ch,
        )
        assert patch.status_code == 200

        # Mock provider webhook + duplicate webhook deduplication + invalid signature rejection
        ev_id = f"ev-{uuid.uuid4().hex[:8]}"
        wh_body = {"event_id": ev_id, "uid": f"mock_stream_{video_id}", "duration": 420, "status": {"state": "ready"}}
        assert client.post("/api/v1/videos/webhook", json=wh_body, headers={"Webhook-Signature": "bad"}).status_code == 401
        w1 = client.post("/api/v1/videos/webhook", json=wh_body, headers={"Webhook-Signature": "valid_mock_signature"})
        w2 = client.post("/api/v1/videos/webhook", json=wh_body, headers={"Webhook-Signature": "valid_mock_signature"})
        assert w1.status_code == 200 and w1.json()["status"] == "accepted"
        assert w2.status_code == 200 and w2.json()["status"] == "deduplicated"

        # Viewer discovery, search, playback, history, like, comment, subscribe, playlist
        disc = client.get("/api/v1/videos?q=Consensus")
        assert disc.status_code == 200
        assert any(v["id"] == video_id for v in disc.json())

        assert client.get(f"/api/v1/videos/{video_id}").status_code == 200
        assert client.post(f"/api/v1/videos/{video_id}/history", headers=vh).status_code == 200
        assert any(v["id"] == video_id for v in client.get("/api/v1/videos/history", headers=vh).json())
        assert client.post(f"/api/v1/videos/{video_id}/like", headers=vh).status_code == 200
        assert client.post(f"/api/v1/videos/{video_id}/comments", json={"content": "Great Raft trace!"}, headers=vh).status_code == 201
        assert len(client.get(f"/api/v1/videos/{video_id}/comments").json()) >= 1
        assert client.post(f"/api/v1/channels/{channel_id}/subscribe", headers=vh).status_code == 200

        pl = client.post("/api/v1/playlists", json={"title": "Systems Track", "visibility": "public"}, headers=vh)
        assert pl.status_code == 201
        pl_id = pl.json()["id"]
        assert client.post(f"/api/v1/playlists/{pl_id}/videos", params={"video_id": video_id}, headers=vh).status_code == 201
        assert client.delete(f"/api/v1/playlists/{pl_id}/videos/{video_id}", headers=vh).status_code == 200

        # AI Pipeline: scope-check, process, transcript timestamps, summary, RAG ask
        sc = client.post("/api/v1/ai/scope-check", json={"title": "Raft consensus", "description": "Python and Go"})
        assert sc.status_code == 200
        proc = client.post(f"/api/v1/ai/process/{video_id}", headers=ch)
        assert proc.status_code == 200
        tr = client.get(f"/api/v1/ai/transcript/{video_id}", headers=vh)
        assert tr.status_code == 200 and len(tr.json()) >= 1
        assert tr.json()[0]["start_time"] < tr.json()[0]["end_time"]
        assert client.get(f"/api/v1/ai/summary/{video_id}", headers=vh).status_code == 200
        ask = client.post(f"/api/v1/ai/ask/{video_id}", json={"question": "How does outbox work?"}, headers=vh)
        assert ask.status_code == 200

        # Studio soft-delete
        assert client.delete(f"/api/v1/videos/{video_id}", headers=ch).status_code == 200
        assert client.get(f"/api/v1/videos/{video_id}").status_code == 404
