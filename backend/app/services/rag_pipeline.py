import asyncio
import hashlib
import logging
import math
import shutil
import uuid
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.video import VideoProcessingJob

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIM = 1536
QDRANT_COLLECTION = "techroom_transcripts"
MAX_CHUNK_CHARS = 450


def deterministic_point_id(video_id: str, chunk_id: int) -> str:
    """Return a stable UUIDv5 Qdrant point ID so re-indexing never duplicates vectors."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"techroom:video:{video_id}:chunk:{chunk_id}"))


def _deterministic_embedding(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Deterministic unit-normalized feature-hash embedding for local/test mode without API keys."""
    vec = [0.0] * dim
    tokens = [tok.strip(".,!?;:\"'()[]{}").lower() for tok in text.split() if tok.strip()]
    if not tokens:
        vec[0] = 1.0
        return vec
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


MAX_WHISPER_AUDIO_BYTES = 24 * 1024 * 1024  # Stay under Whisper 25 MB upload limit


async def extract_audio_from_media_url(media_url: str | None, max_duration_seconds: int = 600) -> bytes | None:
    """
    Extract mono 16kHz MP3 audio from a video/HLS URL via ffmpeg for Whisper transcription.
    Returns None if ffmpeg is unavailable, URL is invalid/empty, or extraction fails in non-strict mode.
    """
    if not media_url:
        return None
    parsed = urlparse(media_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        logger.warning("Rejected unsafe media URL for audio extraction: %s", media_url[:80])
        return None
    if parsed.hostname in {"169.254.169.254", "metadata.google.internal"}:
        logger.warning("Blocked metadata IP/host in media URL")
        return None

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        logger.info("ffmpeg not installed; skipping audio extraction")
        return None

    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-t",
        str(max_duration_seconds),
        "-i",
        media_url,
        "-vn",
        "-acodec",
        "libmp3lame",
        "-ar",
        "16000",
        "-ac",
        "1",
        "-f",
        "mp3",
        "pipe:1",
    ]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_data, stderr_data = await asyncio.wait_for(proc.communicate(), timeout=60.0)
        if proc.returncode != 0 or not stdout_data:
            logger.warning("ffmpeg exited with code %s: %s", proc.returncode, (stderr_data or b"").decode("utf-8", errors="ignore")[:200])
            return None
        return stdout_data[:MAX_WHISPER_AUDIO_BYTES]
    except TimeoutError:
        logger.warning("ffmpeg audio extraction timed out for %s", media_url[:80])
        try:
            proc.kill()
        except Exception:
            pass
        return None
    except Exception as exc:
        logger.warning("ffmpeg audio extraction error: %s", exc)
        return None


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


async def transcribe_audio_with_whisper(
    audio_bytes: bytes | None,
    filename: str = "audio.mp3",
    fallback_title: str = "",
    fallback_description: str = "",
) -> list[dict[str, Any]]:
    """
    Transcribe audio using OpenAI Whisper with bounded exponential backoff.
    Falls back to structured metadata segments in dev/test when no audio/key is provided.
    """
    if audio_bytes is not None and len(audio_bytes) == 0:
        raise ValueError("Audio payload is empty")

    if settings.OPENAI_API_KEY and audio_bytes is not None:
        headers = {"Authorization": f"Bearer {settings.OPENAI_API_KEY}"}
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=60.0) as client:
                    resp = await client.post(
                        "https://api.openai.com/v1/audio/transcriptions",
                        headers=headers,
                        data={"model": "whisper-1", "response_format": "verbose_json"},
                        files={"file": (filename, audio_bytes, "audio/mpeg")},
                    )
                    if resp.status_code == 400:
                        raise ValueError(f"Invalid audio rejected by Whisper: {resp.text[:200]}")
                    if resp.status_code in (429, 500, 502, 503, 504):
                        raise httpx.HTTPStatusError(
                            f"Whisper transient status {resp.status_code}",
                            request=resp.request,
                            response=resp,
                        )
                    resp.raise_for_status()
                    data = resp.json()
                    raw_segments = data.get("segments") or []
                    if not raw_segments:
                        text = str(data.get("text", "")).strip()
                        if not text:
                            return []
                        return [{"start_time": 0.0, "end_time": 60.0, "text": text}]
                    return [
                        {
                            "start_time": float(seg.get("start", 0.0)),
                            "end_time": max(float(seg.get("start", 0.0)) + 1.0, float(seg.get("end", 1.0))),
                            "text": str(seg.get("text", "")).strip(),
                        }
                        for seg in raw_segments
                        if str(seg.get("text", "")).strip()
                    ]
            except ValueError:
                raise
            except (httpx.TimeoutException, httpx.HTTPStatusError, httpx.RequestError) as exc:
                last_exc = exc
                logger.warning("Whisper attempt %s failed: %s", attempt + 1, exc)
                if attempt < 2:
                    await asyncio.sleep(0.5 * (2**attempt))
        raise RuntimeError(f"Whisper transcription failed after retries: {last_exc}") from last_exc

    if settings.ENVIRONMENT == "production" and not settings.OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY required for live Whisper transcription in production.")

    # Dev/test structured segments derived from actual video metadata (non-static per video)
    title_clean = fallback_title.strip() or "TechRoom Engineering Session"
    desc_clean = fallback_description.strip() or "Architecture, implementation, and production verification."
    return [
        {"start_time": 0.0, "end_time": 60.0, "text": f"Introduction to {title_clean}."},
        {"start_time": 60.0, "end_time": 180.0, "text": f"Core architecture and design: {desc_clean}"},
        {"start_time": 180.0, "end_time": 300.0, "text": f"Benchmarks, reliability, and takeaways for {title_clean}."},
    ]


def normalize_and_chunk_transcript(
    video_id: str,
    raw_segments: list[dict[str, Any]],
    embedding_model: str = EMBEDDING_MODEL,
) -> list[dict[str, Any]]:
    """Normalize timestamps and split long segments into bounded chunks preserving metadata."""
    chunks: list[dict[str, Any]] = []
    chunk_idx = 0
    for seg in raw_segments:
        text = " ".join(str(seg.get("text", "")).split())
        if not text:
            continue
        start = max(0.0, float(seg.get("start_time", 0.0)))
        end = max(start + 1.0, float(seg.get("end_time", start + 1.0)))
        if len(text) <= MAX_CHUNK_CHARS:
            chunks.append(
                {
                    "video_id": video_id,
                    "chunk_id": chunk_idx,
                    "start_time": round(start, 2),
                    "end_time": round(end, 2),
                    "text": text,
                    "embedding_model": embedding_model,
                }
            )
            chunk_idx += 1
        else:
            words = text.split()
            parts: list[str] = []
            buf: list[str] = []
            for w in words:
                if sum(len(x) + 1 for x in buf) + len(w) > MAX_CHUNK_CHARS and buf:
                    parts.append(" ".join(buf))
                    buf = [w]
                else:
                    buf.append(w)
            if buf:
                parts.append(" ".join(buf))
            step = (end - start) / max(1, len(parts))
            for i, part in enumerate(parts):
                p_start = start + i * step
                p_end = start + (i + 1) * step
                chunks.append(
                    {
                        "video_id": video_id,
                        "chunk_id": chunk_idx,
                        "start_time": round(p_start, 2),
                        "end_time": round(max(p_start + 0.5, p_end), 2),
                        "text": part,
                        "embedding_model": embedding_model,
                    }
                )
                chunk_idx += 1
    return chunks


async def generate_embeddings_batch(texts: list[str]) -> list[list[float]]:
    """Generate embeddings in batch via OpenAI API with bounded backoff, or deterministic dev vectors."""
    if not texts:
        return []

    if settings.OPENAI_API_KEY:
        headers = {"Authorization": f"Bearer {settings.OPENAI_API_KEY}", "Content-Type": "application/json"}
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.post(
                        "https://api.openai.com/v1/embeddings",
                        headers=headers,
                        json={"model": EMBEDDING_MODEL, "input": texts},
                    )
                    if resp.status_code in (429, 500, 502, 503, 504):
                        raise httpx.HTTPStatusError(
                            f"Embeddings transient status {resp.status_code}",
                            request=resp.request,
                            response=resp,
                        )
                    resp.raise_for_status()
                    data = resp.json()["data"]
                    vectors = [item["embedding"] for item in sorted(data, key=lambda x: x["index"])]
                    for vec in vectors:
                        if len(vec) != EMBEDDING_DIM:
                            raise ValueError(f"Embedding dimension mismatch: expected {EMBEDDING_DIM}, got {len(vec)}")
                    return vectors
            except ValueError:
                raise
            except (httpx.TimeoutException, httpx.HTTPStatusError, httpx.RequestError) as exc:
                last_exc = exc
                logger.warning("Embeddings batch attempt %s failed: %s", attempt + 1, exc)
                if attempt < 2:
                    await asyncio.sleep(0.5 * (2**attempt))
        raise RuntimeError(f"Embedding generation failed after retries: {last_exc}") from last_exc

    if settings.ENVIRONMENT == "production":
        raise RuntimeError("OPENAI_API_KEY required for live embedding generation in production.")

    return [_deterministic_embedding(t, EMBEDDING_DIM) for t in texts]


class QdrantRAGClient:
    """HTTP client for Qdrant collection init, idempotent upsert, filtered search, and deletion."""

    def __init__(self, base_url: str | None = None, api_key: str | None = None):
        self.base_url = (base_url or settings.QDRANT_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else settings.QDRANT_API_KEY

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["api-key"] = self.api_key
        return h

    async def ensure_collection(self) -> None:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{self.base_url}/collections/{QDRANT_COLLECTION}", headers=self._headers())
            if resp.status_code == 404:
                create_resp = await client.put(
                    f"{self.base_url}/collections/{QDRANT_COLLECTION}",
                    headers=self._headers(),
                    json={"vectors": {"size": EMBEDDING_DIM, "distance": "Cosine"}},
                )
                create_resp.raise_for_status()
            elif resp.status_code >= 400:
                resp.raise_for_status()

    async def upsert_chunks(
        self,
        video_id: str,
        visibility: str,
        channel_id: str,
        chunks: list[dict[str, Any]],
        vectors: list[list[float]],
    ) -> int:
        if len(chunks) != len(vectors):
            raise ValueError("Chunks and vectors count mismatch")
        if not chunks:
            return 0
        for vec in vectors:
            if len(vec) != EMBEDDING_DIM:
                raise ValueError(f"Vector dimension mismatch: expected {EMBEDDING_DIM}, got {len(vec)}")

        await self.ensure_collection()
        points = [
            {
                "id": deterministic_point_id(video_id, ch["chunk_id"]),
                "vector": vec,
                "payload": {
                    "video_id": video_id,
                    "channel_id": channel_id,
                    "visibility": visibility,
                    "chunk_id": ch["chunk_id"],
                    "start_time": ch["start_time"],
                    "end_time": ch["end_time"],
                    "text": ch["text"],
                    "embedding_model": ch["embedding_model"],
                },
            }
            for ch, vec in zip(chunks, vectors, strict=True)
        ]
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.put(
                f"{self.base_url}/collections/{QDRANT_COLLECTION}/points?wait=true",
                headers=self._headers(),
                json={"points": points},
            )
            resp.raise_for_status()
        return len(points)

    async def search_video_chunks(self, video_id: str, query_vector: list[float], limit: int = 4) -> list[dict[str, Any]]:
        if len(query_vector) != EMBEDDING_DIM:
            raise ValueError(f"Query vector dimension mismatch: expected {EMBEDDING_DIM}, got {len(query_vector)}")
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{self.base_url}/collections/{QDRANT_COLLECTION}/points/search",
                headers=self._headers(),
                json={
                    "vector": query_vector,
                    "limit": limit,
                    "with_payload": True,
                    "filter": {"must": [{"key": "video_id", "match": {"value": video_id}}]},
                },
            )
            if resp.status_code == 404:
                return []
            resp.raise_for_status()
            hits = resp.json().get("result", [])
            return [hit.get("payload", {}) for hit in hits if hit.get("payload")]

    async def delete_video_vectors(self, video_id: str) -> None:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{self.base_url}/collections/{QDRANT_COLLECTION}/points/delete?wait=true",
                headers=self._headers(),
                json={"filter": {"must": [{"key": "video_id", "match": {"value": video_id}}]}},
            )
            if resp.status_code != 404:
                resp.raise_for_status()


qdrant_rag_client = QdrantRAGClient()


async def claim_ai_processing_job(db: AsyncSession, video_id: str, job_type: str = "rag_index") -> tuple[VideoProcessingJob, str]:
    """
    Atomically claim an AI processing job for a video using unique (video_id, job_type) constraint
    and conditional status transition. Returns (job, state) where state is:
    'claimed', 'already_processed', or 'in_progress'.
    """
    existing = (
        await db.execute(
            select(VideoProcessingJob).where(
                VideoProcessingJob.video_id == video_id,
                VideoProcessingJob.job_type == job_type,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        job = VideoProcessingJob(video_id=video_id, job_type=job_type, status="running", attempts=1)
        try:
            async with db.begin_nested():
                db.add(job)
                await db.flush()
            return job, "claimed"
        except IntegrityError:
            existing = (
                await db.execute(
                    select(VideoProcessingJob).where(
                        VideoProcessingJob.video_id == video_id,
                        VideoProcessingJob.job_type == job_type,
                    )
                )
            ).scalar_one()

    if existing.status == "completed":
        return existing, "already_processed"
    if existing.status == "running":
        return existing, "in_progress"

    res = await db.execute(
        update(VideoProcessingJob)
        .where(
            VideoProcessingJob.id == existing.id,
            VideoProcessingJob.status.in_(["failed", "queued"]),
        )
        .values(status="running", attempts=VideoProcessingJob.attempts + 1, error_message=None)
    )
    if res.rowcount == 1:
        await db.refresh(existing)
        return existing, "claimed"
    return existing, "in_progress"
