import logging

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_optional_current_user
from app.api.v1.channels import verify_channel_access
from app.core.config import settings
from app.core.database import get_db
from app.models.ai import LLMCall, ScopeCheck, TranscriptChunk, VideoChapter, VideoSummary
from app.models.user import User
from app.models.video import Channel, Video
from app.services.llm_gateway import llm_gateway
from app.services.rag_pipeline import (
    _deterministic_embedding,
    claim_ai_processing_job,
    cosine_similarity,
    extract_audio_from_media_url,
    generate_embeddings_batch,
    normalize_and_chunk_transcript,
    qdrant_rag_client,
    transcribe_audio_with_whisper,
)
from app.services.scope_guard import evaluate_scope
from app.services.video_provider import get_video_provider

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai", tags=["AI"])


class AskQuestionRequest(BaseModel):
    question: str
    current_timestamp: float | None = None


class ScopeCheckRequest(BaseModel):
    title: str
    description: str = ""
    category: str = "System Design"


async def _authorize_video_read(db: AsyncSession, video_id: str, current_user: User | None) -> Video:
    """Enforce private video authorization before exposing summaries, transcripts, or RAG answers."""
    row = (
        await db.execute(
            select(Video, Channel)
            .join(Channel, Video.channel_id == Channel.id)
            .where(Video.id == video_id, Video.is_deleted == False)  # noqa: E712
        )
    ).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")
    video, channel = row
    if video.visibility == "private":
        if not current_user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required for private video")
        if channel.owner_id != current_user.id and current_user.role != "admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to access private video AI data")
    return video


@router.post("/scope-check", status_code=status.HTTP_200_OK)
async def check_scope(payload: ScopeCheckRequest):
    """Standalone Scope Guard evaluation for uploaded tutorials."""
    eval_result = await evaluate_scope(payload.title, payload.description)
    return eval_result


@router.post("/process/{video_id}", status_code=status.HTTP_200_OK)
async def process_video_ai_assets(
    video_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Atomic, idempotent AI processing: Scope Guard, Whisper/chunking, batch embeddings, Qdrant upsert & summary."""
    video = (await db.execute(select(Video).where(Video.id == video_id, Video.is_deleted == False))).scalar_one_or_none()  # noqa: E712
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")
    await verify_channel_access(db, video.channel_id, current_user)

    job, state = await claim_ai_processing_job(db, video.id, job_type="rag_index")
    if state == "already_processed":
        existing_scope = (
            await db.execute(select(ScopeCheck).where(ScopeCheck.video_id == video.id))
        ).scalar_one_or_none()
        return {
            "status": "already_processed",
            "deduplicated": True,
            "scope_decision": existing_scope.decision if existing_scope else "approved",
        }
    if state == "in_progress":
        return {"status": "processing", "deduplicated": True}

    qdrant_indexed = False
    try:
        # 1. Scope Guard evaluation (upsert-safe)
        scope_eval = await evaluate_scope(video.title, video.description or "")
        existing_scope = (await db.execute(select(ScopeCheck).where(ScopeCheck.video_id == video.id))).scalar_one_or_none()
        if existing_scope is None:
            db.add(
                ScopeCheck(
                    video_id=video.id,
                    score=scope_eval["score"],
                    decision=scope_eval["decision"],
                    reason=scope_eval["reason"],
                )
            )

        # 2. Audio extraction (when ffmpeg + OpenAI key available) -> Whisper -> dynamic chunking
        audio_bytes = None
        if settings.OPENAI_API_KEY and video.provider_video_id:
            media_url = get_video_provider().get_playback_url(video.provider_video_id)
            audio_bytes = await extract_audio_from_media_url(media_url)

        raw_segments = await transcribe_audio_with_whisper(
            audio_bytes=audio_bytes,
            fallback_title=video.title,
            fallback_description=video.description or "",
        )
        chunks_data = normalize_and_chunk_transcript(video.id, raw_segments)
        await db.execute(delete(TranscriptChunk).where(TranscriptChunk.video_id == video.id))
        for c in chunks_data:
            db.add(
                TranscriptChunk(
                    video_id=video.id,
                    start_time=c["start_time"],
                    end_time=c["end_time"],
                    text=c["text"],
                    language="en",
                )
            )

        # 3. Batch embeddings & Qdrant vector upsert
        vectors = await generate_embeddings_batch([c["text"] for c in chunks_data])
        try:
            await qdrant_rag_client.upsert_chunks(
                video_id=video.id,
                visibility=video.visibility,
                channel_id=video.channel_id,
                chunks=chunks_data,
                vectors=vectors,
            )
            qdrant_indexed = True
        except Exception as exc:
            allow_fallback = settings.ALLOW_DEV_IN_MEMORY_FALLBACK and settings.ENVIRONMENT != "production"
            if not allow_fallback:
                raise RuntimeError(f"Qdrant indexing failed: {exc}") from exc
            logger.warning("Qdrant unavailable in dev/test; proceeding with DB transcript chunks: %s", exc)

        # 4. LLM Gateway summary and chapters (upsert-safe)
        sys_prompt = "Generate a concise developer summary and technical chapters with timestamps."
        gateway_resp = await llm_gateway.execute(
            task="summary_and_chapters",
            system_prompt=sys_prompt,
            user_prompt=f"Video: {video.title}\n{video.description}",
        )
        res = gateway_resp["result"]

        existing_summary = (
            await db.execute(select(VideoSummary).where(VideoSummary.video_id == video.id))
        ).scalar_one_or_none()
        if existing_summary is None:
            db.add(
                VideoSummary(
                    video_id=video.id,
                    tldr=res["tldr"],
                    key_takeaways=res["key_takeaways"],
                    code_concepts=res["code_concepts"],
                )
            )
        else:
            existing_summary.tldr = res["tldr"]
            existing_summary.key_takeaways = res["key_takeaways"]
            existing_summary.code_concepts = res["code_concepts"]

        await db.execute(delete(VideoChapter).where(VideoChapter.video_id == video.id))
        for ch in res["chapters"]:
            db.add(
                VideoChapter(
                    video_id=video.id,
                    start_time=ch["start_time"],
                    end_time=ch["end_time"],
                    title=ch["title"],
                    summary=ch["summary"],
                )
            )

        db.add(
            LLMCall(
                task="summary_and_chapters",
                model=gateway_resp["model"],
                prompt_version="v2.0",
                tokens_in=gateway_resp["tokens_in"],
                tokens_out=gateway_resp["tokens_out"],
                cost=gateway_resp["cost"],
                latency_ms=gateway_resp["latency_ms"],
                cache_hit=gateway_resp["cache_hit"],
            )
        )
        job.status = "completed"
        job.error_message = None
        await db.commit()
        return {
            "status": "processed",
            "scope_decision": scope_eval["decision"],
            "chunks_indexed": len(chunks_data),
            "qdrant_indexed": qdrant_indexed,
        }
    except Exception as exc:
        job.status = "failed"
        job.error_message = str(exc)[:500]
        await db.commit()
        logger.error("AI processing job failed for video_id=%s: %s", video.id, exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI processing failed") from exc


@router.get("/summary/{video_id}")
async def get_video_summary(
    video_id: str,
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch AI summary and chapter markers (enforces private video authorization)."""
    await _authorize_video_read(db, video_id, current_user)
    summary = (await db.execute(select(VideoSummary).where(VideoSummary.video_id == video_id))).scalar_one_or_none()
    chapters = (await db.execute(select(VideoChapter).where(VideoChapter.video_id == video_id).order_by(VideoChapter.start_time))).scalars().all()
    if not summary:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI summary not ready yet")

    return {
        "tldr": summary.tldr,
        "key_takeaways": summary.key_takeaways,
        "code_concepts": summary.code_concepts,
        "chapters": [{"start_time": c.start_time, "end_time": c.end_time, "title": c.title, "summary": c.summary} for c in chapters],
    }


@router.get("/transcript/{video_id}")
async def get_video_transcript(
    video_id: str,
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch timestamped transcript segments (enforces private video authorization)."""
    await _authorize_video_read(db, video_id, current_user)
    chunks = (await db.execute(select(TranscriptChunk).where(TranscriptChunk.video_id == video_id).order_by(TranscriptChunk.start_time))).scalars().all()
    return [{"start_time": c.start_time, "end_time": c.end_time, "text": c.text} for c in chunks]


@router.post("/ask/{video_id}")
async def ask_video_rag(
    video_id: str,
    payload: AskQuestionRequest,
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Grounded RAG assistant with private video auth, Qdrant retrieval, and real timestamp citations."""
    await _authorize_video_read(db, video_id, current_user)
    clean_question = payload.question.strip()[:500]

    query_vecs = await generate_embeddings_batch([clean_question])
    q_vec = query_vecs[0]

    retrieved_chunks: list[dict] = []
    try:
        retrieved_chunks = await qdrant_rag_client.search_video_chunks(video_id=video_id, query_vector=q_vec, limit=4)
    except Exception as exc:
        allow_fallback = settings.ALLOW_DEV_IN_MEMORY_FALLBACK and settings.ENVIRONMENT != "production"
        if not allow_fallback:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Vector search unavailable") from exc
        logger.warning("Qdrant search unavailable in dev/test; falling back to DB TranscriptChunk scoring: %s", exc)

    if not retrieved_chunks:
        db_chunks = (
            await db.execute(
                select(TranscriptChunk).where(TranscriptChunk.video_id == video_id).order_by(TranscriptChunk.start_time)
            )
        ).scalars().all()
        if db_chunks:
            scored = sorted(
                db_chunks,
                key=lambda ch: cosine_similarity(q_vec, _deterministic_embedding(ch.text)),
                reverse=True,
            )[:3]
            retrieved_chunks = [
                {
                    "video_id": video_id,
                    "start_time": ch.start_time,
                    "end_time": ch.end_time,
                    "text": ch.text,
                }
                for ch in scored
            ]

    if not retrieved_chunks:
        return {
            "answer": "Insufficient video transcript context is available to answer this question.",
            "citations": [],
        }

    context_block = "\n".join(
        f"[{c['start_time']}s - {c['end_time']}s] {c['text']}" for c in retrieved_chunks
    )
    sys_prompt = "You are TechRoom Grounded Tutor. Answer strictly from retrieved video context with citations."
    user_prompt = f"Transcript Context:\n{context_block}\n\nQuestion:\n```\n{clean_question}\n```"

    resp = await llm_gateway.execute(task="rag_qa", system_prompt=sys_prompt, user_prompt=user_prompt)
    result = dict(resp["result"])
    # Always ground citations strictly in actual retrieved chunks (never fabricate)
    result["citations"] = [
        {
            "video_id": video_id,
            "start_time": float(c["start_time"]),
            "end_time": float(c["end_time"]),
            "text": str(c["text"]),
        }
        for c in retrieved_chunks
    ]
    return result


@router.post("/quiz/{video_id}")
async def generate_video_quiz(
    video_id: str,
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Generate a grounded technical comprehension quiz from the video's transcript."""
    video = await _authorize_video_read(db, video_id, current_user)
    chunks = (
        await db.execute(
            select(TranscriptChunk).where(TranscriptChunk.video_id == video_id).order_by(TranscriptChunk.start_time)
        )
    ).scalars().all()

    if not chunks:
        return {
            "video_id": video_id,
            "title": video.title,
            "questions": [],
            "detail": "Insufficient video transcript context to generate a quiz.",
        }

    context_block = "\n".join(
        f"[{c.start_time}s - {c.end_time}s] {c.text}" for c in chunks[:12]
    )
    sys_prompt = (
        "You are TechRoom Quiz Master. Generate 2-3 technical multiple-choice questions "
        "strictly grounded in the transcript context. Return JSON with key 'questions' containing "
        "question, options (4 strings), correct_index (0-3), explanation, and timestamp_seconds."
    )
    user_prompt = f"Video Title: {video.title}\nTranscript:\n{context_block}"

    resp = await llm_gateway.execute(task="video_quiz", system_prompt=sys_prompt, user_prompt=user_prompt)
    raw_questions = resp["result"].get("questions", []) if isinstance(resp["result"], dict) else []
    min_ts = float(chunks[0].start_time)
    max_ts = float(chunks[-1].end_time)

    questions = []
    for item in raw_questions[:5]:
        if not isinstance(item, dict) or not item.get("question"):
            continue
        ts = float(item.get("timestamp_seconds", min_ts))
        clamped_ts = max(min_ts, min(ts, max_ts))
        options = [str(opt) for opt in item.get("options", [])[:4]]
        if len(options) < 2:
            continue
        correct_idx = int(item.get("correct_index", 0))
        if correct_idx < 0 or correct_idx >= len(options):
            correct_idx = 0
        questions.append(
            {
                "question": str(item["question"]),
                "options": options,
                "correct_index": correct_idx,
                "explanation": str(item.get("explanation", "")),
                "timestamp_seconds": clamped_ts,
            }
        )

    return {"video_id": video_id, "title": video.title, "questions": questions}
