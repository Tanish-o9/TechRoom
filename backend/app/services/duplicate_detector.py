from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.video import ContentModeration, Video


async def check_video_duplicates(
    db: AsyncSession,
    sha256_hash: str | None = None,
    perceptual_fingerprint: str | None = None,
    audio_fingerprint: str | None = None,
    exclude_video_id: str | None = None,
) -> list[dict]:
    """
    Detect exact file hash and perceptual/audio fingerprint matches across existing videos.
    Returns moderation signals without auto-rejecting solely on title/description.
    """
    signals: list[dict] = []

    if sha256_hash:
        query = select(Video).where(
            Video.sha256_hash == sha256_hash,
            Video.is_deleted == False,  # noqa: E712
        )
        if exclude_video_id:
            query = query.where(Video.id != exclude_video_id)
        exact_matches = (await db.execute(query)).scalars().all()
        for match in exact_matches:
            signals.append(
                {
                    "signal_type": "exact_sha256_match",
                    "matched_video_id": match.id,
                    "similarity_score": 1.0,
                    "notes": f"Exact SHA-256 file hash match with video '{match.title}' ({match.id}).",
                }
            )

    if perceptual_fingerprint:
        query = select(Video).where(
            Video.perceptual_fingerprint == perceptual_fingerprint,
            Video.is_deleted == False,  # noqa: E712
        )
        if exclude_video_id:
            query = query.where(Video.id != exclude_video_id)
        visual_matches = (await db.execute(query)).scalars().all()
        for match in visual_matches:
            if not any(s["matched_video_id"] == match.id for s in signals):
                signals.append(
                    {
                        "signal_type": "perceptual_similarity",
                        "matched_video_id": match.id,
                        "similarity_score": 0.95,
                        "notes": f"Perceptual visual fingerprint match with video '{match.title}' ({match.id}).",
                    }
                )

    if audio_fingerprint:
        query = select(Video).where(
            Video.audio_fingerprint == audio_fingerprint,
            Video.is_deleted == False,  # noqa: E712
        )
        if exclude_video_id:
            query = query.where(Video.id != exclude_video_id)
        audio_matches = (await db.execute(query)).scalars().all()
        for match in audio_matches:
            if not any(s["matched_video_id"] == match.id for s in signals):
                signals.append(
                    {
                        "signal_type": "audio_similarity",
                        "matched_video_id": match.id,
                        "similarity_score": 0.92,
                        "notes": f"Audio fingerprint match with video '{match.title}' ({match.id}).",
                    }
                )

    return signals


async def record_moderation_signals(db: AsyncSession, video_id: str, signals: list[dict]) -> None:
    """Persist duplicate detection moderation signals for review."""
    for sig in signals:
        db.add(
            ContentModeration(
                video_id=video_id,
                signal_type=sig["signal_type"],
                matched_video_id=sig["matched_video_id"],
                similarity_score=sig["similarity_score"],
                status="flagged",
                notes=sig["notes"],
            )
        )
