import hashlib
import hmac
import time
from abc import ABC, abstractmethod

from app.core.config import settings


class VideoProvider(ABC):
    """Abstract interface decoupling platform from Cloudflare Stream or S3/Mux."""

    @abstractmethod
    async def generate_direct_upload_url(self, video_id: str, max_duration_seconds: int = 3600) -> dict:
        """Return provider upload URL and provider asset id."""

    @abstractmethod
    def verify_webhook_signature(self, signature_header: str, body_bytes: bytes) -> bool:
        """Verify authenticity of webhook payload."""

    @abstractmethod
    def get_playback_url(self, provider_video_id: str) -> str:
        """Return HLS manifest URL."""


class MockVideoProvider(VideoProvider):
    """Zero-dependency local/test provider (blocked in production)."""

    async def generate_direct_upload_url(self, video_id: str, max_duration_seconds: int = 3600) -> dict:
        return {
            "upload_url": f"http://localhost:8000/api/v1/videos/mock-upload/{video_id}",
            "provider_video_id": f"mock_stream_{video_id}",
        }

    def verify_webhook_signature(self, signature_header: str, body_bytes: bytes) -> bool:
        if settings.ENVIRONMENT == "production":
            return False
        return signature_header == "valid_mock_signature"

    def get_playback_url(self, provider_video_id: str) -> str:
        streams = [
            "https://archive.org/download/MIT6.00SCS11/MIT6_00SCS11_lec01_300k.mp4",
            "https://archive.org/download/MIT6.00SCS11/MIT6_00SCS11_lec02_300k.mp4",
            "https://archive.org/download/MIT6.00SCS11/MIT6_00SCS11_lec03_300k.mp4",
            "https://archive.org/download/MIT6.00SCS11/MIT6_00SCS11_lec04_300k.mp4",
            "https://archive.org/download/MIT6.00SCS11/MIT6_00SCS11_lec05_300k.mp4",
            "https://archive.org/download/MIT6.00SCS11/MIT6_00SCS11_lec06_300k.mp4",
            "https://archive.org/download/MIT6.00SCS11/MIT6_00SCS11_lec07_300k.mp4",
            "https://archive.org/download/MIT6.00SCS11/MIT6_00SCS11_lec08_300k.mp4",
        ]
        idx = abs(hash(provider_video_id)) % len(streams)
        return streams[idx]


class CloudflareStreamProvider(VideoProvider):
    """Production Cloudflare Stream implementation with TUS direct upload & HMAC-SHA256 webhooks."""

    def __init__(self):
        self.account_id = settings.CLOUDFLARE_STREAM_ACCOUNT_ID
        self.api_token = settings.CLOUDFLARE_STREAM_API_TOKEN
        self.webhook_secret = settings.CLOUDFLARE_WEBHOOK_SECRET or settings.SECRET_KEY

    async def generate_direct_upload_url(self, video_id: str, max_duration_seconds: int = 3600) -> dict:
        import httpx

        url = f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/stream/direct_upload"
        headers = {"Authorization": f"Bearer {self.api_token}", "Content-Type": "application/json"}
        payload = {"maxDurationSeconds": max_duration_seconds, "meta": {"techroom_video_id": video_id}}
        async with httpx.AsyncClient() as client:
            resp = await client.post(url, json=payload, headers=headers, timeout=15.0)
            resp.raise_for_status()
            data = resp.json()
            return {
                "upload_url": data["result"]["uploadURL"],
                "provider_video_id": data["result"]["uid"],
            }

    def verify_webhook_signature(self, signature_header: str, body_bytes: bytes) -> bool:
        """Verify Cloudflare Stream Webhook-Signature header (`time=<ts>,sig1=<hmac>`)."""
        if not self.webhook_secret or not signature_header:
            return False

        # Support Cloudflare `time=...,sig1=...` format as well as raw hex HMAC
        parts = {}
        for item in signature_header.split(","):
            if "=" in item:
                k, v = item.strip().split("=", 1)
                parts[k] = v

        if "time" in parts and "sig1" in parts:
            try:
                ts = int(parts["time"])
                if abs(time.time() - ts) > 300:  # 5-minute replay window
                    return False
            except ValueError:
                return False
            signed_payload = f"{parts['time']}.".encode() + body_bytes
            expected = hmac.new(self.webhook_secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
            return hmac.compare_digest(parts["sig1"], expected)

        expected = hmac.new(self.webhook_secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature_header, expected)

    def get_playback_url(self, provider_video_id: str) -> str:
        return f"https://customer-{self.account_id}.cloudflarestream.com/{provider_video_id}/manifest/video.m3u8"


def get_video_provider() -> VideoProvider:
    if settings.VIDEO_PROVIDER == "cloudflare":
        if not settings.CLOUDFLARE_STREAM_API_TOKEN or not settings.CLOUDFLARE_STREAM_ACCOUNT_ID:
            raise RuntimeError("VIDEO_PROVIDER=cloudflare requires CLOUDFLARE_STREAM_ACCOUNT_ID and CLOUDFLARE_STREAM_API_TOKEN.")
        return CloudflareStreamProvider()
    if settings.ENVIRONMENT == "production":
        raise RuntimeError("MockVideoProvider cannot be used in production. Configure Cloudflare Stream.")
    return MockVideoProvider()
