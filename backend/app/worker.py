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
