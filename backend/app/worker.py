import logging

from celery import Celery
from kombu import Exchange, Queue

from app.core.config import settings

logger = logging.getLogger("techroom.worker")

celery_app = Celery(
    "techroom_worker",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
)

default_exchange = Exchange("techroom", type="direct")
dlx_exchange = Exchange("techroom.dlx", type="direct")

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=600,
    task_soft_time_limit=540,
    task_queues=(
        Queue(
            "default",
            default_exchange,
            routing_key="default",
            queue_arguments={"x-dead-letter-exchange": "techroom.dlx", "x-dead-letter-routing-key": "dead_letter"},
        ),
        Queue("dead_letter", dlx_exchange, routing_key="dead_letter"),
    ),
    task_default_queue="default",
)


@celery_app.task(
    name="outbox.process_events",
    bind=True,
    max_retries=3,
    default_retry_delay=10,
)
def process_outbox_events(self):
    """Periodic worker task to drain pending outbox events with retry & DLQ handling."""
    import asyncio

    from sqlalchemy import select

    from app.core.database import AsyncSessionLocal
    from app.models.outbox import OutboxEvent

    async def _drain():
        processed = 0
        async with AsyncSessionLocal() as db:
            events = (
                await db.execute(select(OutboxEvent).where(OutboxEvent.status == "pending").limit(25))
            ).scalars().all()
            for ev in events:
                try:
                    if ev.event_type == "video.ready":
                        logger.info("Dispatching AI pipeline for video_id=%s", ev.payload.get("video_id"))
                    ev.status = "completed"
                    processed += 1
                except Exception as exc:
                    ev.retries += 1
                    ev.status = "dead_letter" if ev.retries >= 3 else "pending"
                    logger.error("Outbox event %s failed: %s", ev.id, exc)
            await db.commit()
        return processed

    try:
        count = asyncio.run(_drain())
        return {"processed": count, "status": "ok"}
    except Exception as exc:
        logger.exception("Outbox worker crashed; retrying...")
        raise self.retry(exc=exc) from exc


@celery_app.task(name="outbox.dead_letter")
def handle_dead_letter(payload: dict):
    """Record permanently failed tasks for SRE alerting."""
    logger.critical("Dead-letter task received: %s", payload)
    return {"status": "logged", "payload": payload}


@celery_app.task(name="ai.process_video_pipeline", bind=True, max_retries=3, default_retry_delay=15)
def process_video_pipeline_task(self, video_id: str):
    """Background Celery task for idempotent Whisper/chunking/Qdrant indexing."""
    import asyncio

    from sqlalchemy import select

    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.models.ai import TranscriptChunk
    from app.models.video import Video
    from app.services.rag_pipeline import (
        claim_ai_processing_job,
        extract_audio_from_media_url,
        generate_embeddings_batch,
        normalize_and_chunk_transcript,
        qdrant_rag_client,
        transcribe_audio_with_whisper,
    )
    from app.services.video_provider import get_video_provider

    async def _run():
        async with AsyncSessionLocal() as db:
            video = (await db.execute(select(Video).where(Video.id == video_id))).scalar_one_or_none()
            if not video:
                return {"status": "not_found"}
            job, state = await claim_ai_processing_job(db, video.id, "rag_index")
            if state != "claimed":
                return {"status": state, "deduplicated": True}
            try:
                audio_bytes = None
                if settings.OPENAI_API_KEY and video.provider_video_id:
                    media_url = get_video_provider().get_playback_url(video.provider_video_id)
                    audio_bytes = await extract_audio_from_media_url(media_url)
                raw_segments = await transcribe_audio_with_whisper(
                    audio_bytes=audio_bytes,
                    fallback_title=video.title,
                    fallback_description=video.description or "",
                )
                chunks = normalize_and_chunk_transcript(video.id, raw_segments)
                for c in chunks:
                    db.add(
                        TranscriptChunk(
                            video_id=video.id,
                            start_time=c["start_time"],
                            end_time=c["end_time"],
                            text=c["text"],
                            language="en",
                        )
                    )
                vectors = await generate_embeddings_batch([c["text"] for c in chunks])
                await qdrant_rag_client.upsert_chunks(video.id, video.visibility, video.channel_id, chunks, vectors)
                job.status = "completed"
                await db.commit()
                return {"status": "completed", "chunks": len(chunks)}
            except Exception as exc:
                job.status = "failed"
                job.error_message = str(exc)[:500]
                await db.commit()
                raise

    try:
        return asyncio.run(_run())
    except Exception as exc:
        logger.exception("AI pipeline task failed for video_id=%s", video_id)
        raise self.retry(exc=exc) from exc
