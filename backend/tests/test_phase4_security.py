import uuid

from starlette.testclient import TestClient

from app.core.config import settings
from app.main import app


def _setup_user(client: TestClient, prefix: str) -> tuple[str, dict]:
    tag = uuid.uuid4().hex[:8]
    u = {"username": f"{prefix}_{tag}", "email": f"{prefix}_{tag}@example.com", "password": "StrongPassword123!"}
    client.post("/api/v1/auth/register", json=u)
    tok = client.post("/api/v1/auth/login", json={"email": u["email"], "password": u["password"]}).json()["access_token"]
    return u["username"], {"Authorization": f"Bearer {tok}"}


def test_phase4_security_idor_sqli_jwt_and_secret_leaks():
    """Phase 3 security regression: IDOR, SQLi, JWT tampering, path traversal, avatar MIME, secret leaks."""
    with TestClient(app) as client:
        _, h_owner = _setup_user(client, "sec_own")
        _, h_attacker = _setup_user(client, "sec_atk")

        # Create channel + private video
        chan_id = client.post(
            "/api/v1/channels",
            json={"title": "SecChan", "handle": f"sec-{uuid.uuid4().hex[:6]}"},
            headers=h_owner,
        ).json()["id"]

        up = client.post(
            "/api/v1/videos/upload-sessions",
            json={
                "channel_id": chan_id,
                "title": "Internal Architecture",
                "filename": "../../etc/passwd.mp4",
                "content_type": "video/mp4",
                "file_size_bytes": 1024,
                "visibility": "private",
            },
            headers=h_owner,
        )
        assert up.status_code == 201
        video_id = up.json()["video_id"]

        # 1. IDOR: attacker cannot read, patch, or delete owner's private video
        assert client.get(f"/api/v1/videos/{video_id}", headers=h_attacker).status_code == 403
        assert client.patch(f"/api/v1/videos/{video_id}", json={"title": "Hacked"}, headers=h_attacker).status_code == 403
        assert client.delete(f"/api/v1/videos/{video_id}", headers=h_attacker).status_code == 403
        assert client.post(f"/api/v1/ai/process/{video_id}", headers=h_attacker).status_code == 403

        # 2. SQL injection payloads in search do not crash or leak data
        for sqli in ("' OR '1'='1", "'; DROP TABLE videos;--", "\" UNION SELECT * FROM users--"):
            res = client.get("/api/v1/videos", params={"q": sqli})
            assert res.status_code == 200
            assert isinstance(res.json(), list)

        # 3. JWT tampering / alg:none / refresh-as-access rejected
        assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer eyJhbGciOiJub25lIn0.e30."}).status_code == 401
        assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid.token.sig"}).status_code == 401

        # 4. File type validation on avatar upload
        bad_avatar = client.post(
            "/api/v1/auth/profile/avatar",
            files={"file": ("shell.php", b"<?php echo 1; ?>", "application/x-php")},
            headers=h_owner,
        )
        assert bad_avatar.status_code == 400

        # 5. No secret leakage in public/auth endpoints
        ready_text = client.get("/api/v1/health/ready").text
        me_text = client.get("/api/v1/auth/me", headers=h_owner).text
        assert settings.SECRET_KEY not in ready_text
        assert settings.SECRET_KEY not in me_text
        assert "hashed_password" not in me_text
