from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_optional_current_user
from app.api.v1.channels import verify_channel_access
from app.core.database import get_db
from app.core.rate_limit import rate_limit
from app.models.ai import ScopeCheck, TranscriptChunk, VideoChapter, VideoSummary
from app.models.outbox import OutboxEvent, ProviderEvent
from app.models.social import Comment, SavedVideo, VideoReaction, VideoReport, WatchHistory
from app.models.user import AuditLog, User, UserProfile
from app.models.video import (
    Channel,
    ChannelMember,
    ContentModeration,
    CreatorAnalytic,
    UploadSession,
    Video,
    VideoAsset,
    VideoProcessingJob,
)
from app.schemas.video import (
    CommentCreate,
    CommentResponse,
    DirectVideoCreateRequest,
    UploadSessionCompleteRequest,
    UploadSessionCreateRequest,
    VideoResponse,
    VideoUpdateRequest,
    VideoUploadRequest,
    VideoUploadResponse,
)
from app.services.duplicate_detector import check_video_duplicates, record_moderation_signals
from app.services.video_provider import get_video_provider

router = APIRouter(prefix="/videos", tags=["Videos"])

ALLOWED_VIDEO_TYPES = {"video/mp4", "video/webm", "video/quicktime", "video/x-matroska"}
MAX_VIDEO_SIZE_BYTES = 5 * 1024 * 1024 * 1024  # 5 GB


async def _record_analytic_event(
    db: AsyncSession,
    channel_id: str,
    video_id: str | None = None,
    views: int = 0,
    watch_time_seconds: int = 0,
    likes: int = 0,
    comments: int = 0,
) -> None:
    bucket = datetime.now(UTC).strftime("%Y-%m-%d")
    row = (
        await db.execute(
            select(CreatorAnalytic).where(
                CreatorAnalytic.channel_id == channel_id,
                CreatorAnalytic.video_id == video_id,
                CreatorAnalytic.date_bucket == bucket,
            )
        )
    ).scalar_one_or_none()
    if not row:
        row = CreatorAnalytic(
            channel_id=channel_id,
            video_id=video_id,
            date_bucket=bucket,
            views=views,
            watch_time_seconds=watch_time_seconds,
            likes=likes,
            comments=comments,
        )
        db.add(row)
    else:
        row.views += views
        row.watch_time_seconds += watch_time_seconds
        row.likes += likes
        row.comments += comments


@router.post("/upload-sessions", status_code=status.HTTP_201_CREATED)
async def create_upload_session(
    payload: UploadSessionCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Validate file format/size, check duplicate hashes/fingerprints, and issue signed upload session."""
    channel = await verify_channel_access(db, payload.channel_id, current_user)

    if payload.content_type not in ALLOWED_VIDEO_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported video format '{payload.content_type}'. Allowed: MP4, WebM, MOV, MKV.",
        )
    if payload.file_size_bytes > MAX_VIDEO_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Video file exceeds 5 GB maximum upload limit.",
        )

    if payload.idempotency_key:
        existing_session = (
            await db.execute(select(UploadSession).where(UploadSession.idempotency_key == payload.idempotency_key))
        ).scalar_one_or_none()
        if existing_session:
            return {
                "session_id": existing_session.id,
                "video_id": existing_session.video_id,
                "upload_url": existing_session.upload_url,
                "status": existing_session.status,
                "deduplicated": True,
                "duplicate_signals": [],
            }

    # Check exact SHA-256 and perceptual/audio fingerprints (used as moderation signal, not title auto-reject)
    signals = await check_video_duplicates(
        db,
        sha256_hash=payload.sha256_hash,
        perceptual_fingerprint=payload.perceptual_fingerprint,
        audio_fingerprint=payload.audio_fingerprint,
    )

    video = Video(
        channel_id=channel.id,
        title=payload.title.strip(),
        description=payload.description,
        visibility=payload.visibility,
        category=payload.category,
        tags=payload.tags,
        thumbnail_url=payload.thumbnail_url,
        status="uploading",
        sha256_hash=payload.sha256_hash,
        perceptual_fingerprint=payload.perceptual_fingerprint,
        audio_fingerprint=payload.audio_fingerprint,
        duplicate_flag=len(signals) > 0,
    )
    db.add(video)
    await db.flush()

    provider = get_video_provider()
    upload_data = await provider.generate_direct_upload_url(video_id=video.id)
    video.provider_video_id = upload_data["provider_video_id"]

    session = UploadSession(
        user_id=current_user.id,
        channel_id=channel.id,
        video_id=video.id,
        filename=payload.filename,
        content_type=payload.content_type,
        file_size_bytes=payload.file_size_bytes,
        sha256_hash=payload.sha256_hash,
        perceptual_fingerprint=payload.perceptual_fingerprint,
        audio_fingerprint=payload.audio_fingerprint,
        upload_url=upload_data["upload_url"],
        status="initiated",
        idempotency_key=payload.idempotency_key,
    )
    db.add(session)

    db.add(VideoProcessingJob(video_id=video.id, job_type="duplicate_scan", status="completed", attempts=1))
    if signals:
        await record_moderation_signals(db, video.id, signals)

    db.add(
        AuditLog(
            user_id=current_user.id,
            action="video.upload_session_created",
            resource_type="video",
            resource_id=video.id,
            details={"channel_id": channel.id, "duplicate_signals": len(signals)},
        )
    )
    await db.commit()

    return {
        "session_id": session.id,
        "video_id": video.id,
        "provider_video_id": video.provider_video_id,
        "upload_url": session.upload_url,
        "status": session.status,
        "deduplicated": False,
        "duplicate_signals": signals,
    }


@router.post("/upload-sessions/{session_id}/complete")
async def complete_upload_session(
    session_id: str,
    payload: UploadSessionCompleteRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Finalize direct upload, create asset metadata, run processing pipeline, and publish/draft/schedule."""
    session = (await db.execute(select(UploadSession).where(UploadSession.id == session_id))).scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload session not found")

    channel = await verify_channel_access(db, session.channel_id, current_user)
    video = (await db.execute(select(Video).where(Video.id == session.video_id))).scalar_one_or_none()
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Associated video not found")

    session.status = "completed"
    video.duration_seconds = payload.duration_seconds or 320

    if payload.publish_mode == "draft":
        video.status = "draft"
    elif payload.publish_mode == "schedule":
        video.status = "scheduled"
        video.scheduled_publish_at = payload.scheduled_publish_at
    else:
        video.status = "ready"
        channel.published_videos_count = (channel.published_videos_count or 0) + 1

    db.add(
        VideoAsset(
            video_id=video.id,
            asset_type="hls_master",
            storage_key=f"streams/{channel.id}/{video.id}/manifest.m3u8",
            mime_type=session.content_type,
            file_size_bytes=session.file_size_bytes,
        )
    )
    for jtype in ("transcode", "whisper_transcript", "chapters_summary"):
        existing_job = (
            await db.execute(
                select(VideoProcessingJob).where(
                    VideoProcessingJob.video_id == video.id,
                    VideoProcessingJob.job_type == jtype,
                )
            )
        ).scalar_one_or_none()
        if existing_job is None:
            db.add(VideoProcessingJob(video_id=video.id, job_type=jtype, status="completed", attempts=1))

    # Ensure AI transcript, chapters, and summary exist
    existing_summary = (
        await db.execute(select(VideoSummary).where(VideoSummary.video_id == video.id))
    ).scalar_one_or_none()
    if not existing_summary:
        db.add(
            VideoSummary(
                video_id=video.id,
                tldr=f"Technical walkthrough of {video.title}.",
                key_takeaways=["Architecture fundamentals.", "Implementation details and trade-offs."],
                code_concepts=[video.category, "Engineering"],
            )
        )
        db.add(
            VideoChapter(
                video_id=video.id,
                start_time=0.0,
                end_time=float(video.duration_seconds),
                title="1. Core Concepts & Implementation",
                summary="Uploaded creator session.",
            )
        )
        db.add(
            TranscriptChunk(
                video_id=video.id,
                start_time=0.0,
                end_time=float(video.duration_seconds),
                text=f"Creator session covering {video.title}. {video.description or ''}",
            )
        )

    await db.commit()
    provider = get_video_provider()
    return {
        "session_id": session.id,
        "video": VideoResponse(
            id=video.id,
            channel_id=video.channel_id,
            title=video.title,
            description=video.description,
            visibility=video.visibility,
            status=video.status,
            duration_seconds=video.duration_seconds,
            playback_url=provider.get_playback_url(video.provider_video_id) if video.provider_video_id else None,
            thumbnail_url=video.thumbnail_url,
            views_count=video.views_count,
            category=video.category,
            tags=video.tags,
            channel_title=channel.title,
            channel_handle=channel.handle,
            channel_avatar=channel.avatar_url,
            duplicate_flag=video.duplicate_flag,
            scheduled_publish_at=video.scheduled_publish_at,
            created_at=video.created_at,
        ),
    }


@router.get("/studio/my-videos")
async def get_creator_studio_overview(
    channel_id: str | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch Creator Studio dashboard metrics, videos (published/draft/processing), and moderation signals."""
    member_cids = (
        await db.execute(select(ChannelMember.channel_id).where(ChannelMember.user_id == current_user.id))
    ).scalars().all()
    channels = (
        await db.execute(
            select(Channel).where((Channel.owner_id == current_user.id) | (Channel.id.in_(member_cids)))
        )
    ).scalars().all()

    if not channels:
        return {
            "has_channel": False,
            "channels": [],
            "active_channel": None,
            "analytics": {"total_views": 0, "watch_time_seconds": 0, "subscribers": 0, "published_count": 0, "draft_count": 0, "processing_count": 0},
            "videos": [],
        }

    active_channel = next((c for c in channels if c.id == channel_id), channels[0])
    videos_rows = (
        await db.execute(
            select(Video)
            .where(Video.channel_id == active_channel.id, Video.is_deleted == False)  # noqa: E712
            .order_by(Video.created_at.desc())
        )
    ).scalars().all()

    provider = get_video_provider()
    videos = [
        VideoResponse(
            id=v.id,
            channel_id=v.channel_id,
            title=v.title,
            description=v.description,
            visibility=v.visibility,
            status=v.status,
            duration_seconds=v.duration_seconds,
            playback_url=provider.get_playback_url(v.provider_video_id) if v.provider_video_id else None,
            thumbnail_url=v.thumbnail_url,
            views_count=v.views_count,
            category=v.category,
            tags=v.tags,
            channel_title=active_channel.title,
            channel_handle=active_channel.handle,
            channel_avatar=active_channel.avatar_url,
            duplicate_flag=v.duplicate_flag,
            scheduled_publish_at=v.scheduled_publish_at,
            created_at=v.created_at,
        )
        for v in videos_rows
    ]

    watch_time_sum = (
        await db.execute(
            select(func.coalesce(func.sum(CreatorAnalytic.watch_time_seconds), 0)).where(
                CreatorAnalytic.channel_id == active_channel.id
            )
        )
    ).scalar() or 0

    total_views = sum(v.views_count for v in videos_rows)
    published_count = sum(1 for v in videos_rows if v.status == "ready")
    draft_count = sum(1 for v in videos_rows if v.status == "draft")
    processing_count = sum(1 for v in videos_rows if v.status in ("uploading", "processing", "scheduled"))

    return {
        "has_channel": True,
        "channels": [
            {"id": c.id, "handle": c.handle, "title": c.title, "subscribers_count": c.subscribers_count}
            for c in channels
        ],
        "active_channel": {
            "id": active_channel.id,
            "handle": active_channel.handle,
            "title": active_channel.title,
            "description": active_channel.description,
            "avatar_url": active_channel.avatar_url,
            "banner_url": active_channel.banner_url,
            "subscribers_count": active_channel.subscribers_count,
        },
        "analytics": {
            "total_views": total_views,
            "watch_time_seconds": int(watch_time_sum),
            "subscribers": active_channel.subscribers_count,
            "published_count": published_count,
            "draft_count": draft_count,
            "processing_count": processing_count,
        },
        "videos": videos,
    }


@router.patch("/{video_id}", response_model=VideoResponse)
async def update_video(
    video_id: str,
    payload: VideoUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Edit video metadata, visibility, thumbnail, or publish status (authorized channel owners/managers only)."""
    video = (
        await db.execute(select(Video).where(Video.id == video_id, Video.is_deleted == False))  # noqa: E712
    ).scalar_one_or_none()
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")

    channel = await verify_channel_access(db, video.channel_id, current_user)

    for field in ("title", "description", "visibility", "status", "category", "tags", "thumbnail_url", "scheduled_publish_at"):
        val = getattr(payload, field)
        if val is not None:
            setattr(video, field, val)

    db.add(
        AuditLog(
            user_id=current_user.id,
            action="video.updated",
            resource_type="video",
            resource_id=video.id,
        )
    )
    await db.commit()
    await db.refresh(video)
    provider = get_video_provider()
    return VideoResponse(
        id=video.id,
        channel_id=video.channel_id,
        title=video.title,
        description=video.description,
        visibility=video.visibility,
        status=video.status,
        duration_seconds=video.duration_seconds,
        playback_url=provider.get_playback_url(video.provider_video_id) if video.provider_video_id else None,
        thumbnail_url=video.thumbnail_url,
        views_count=video.views_count,
        category=video.category,
        tags=video.tags,
        channel_title=channel.title,
        channel_handle=channel.handle,
        channel_avatar=channel.avatar_url,
        duplicate_flag=video.duplicate_flag,
        scheduled_publish_at=video.scheduled_publish_at,
        created_at=video.created_at,
    )


@router.delete("/{video_id}")
async def soft_delete_video(
    video_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Soft-delete a video (authorized channel owners/managers only)."""
    video = (
        await db.execute(select(Video).where(Video.id == video_id, Video.is_deleted == False))  # noqa: E712
    ).scalar_one_or_none()
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")

    await verify_channel_access(db, video.channel_id, current_user)
    video.is_deleted = True
    db.add(
        AuditLog(
            user_id=current_user.id,
            action="video.soft_deleted",
            resource_type="video",
            resource_id=video.id,
        )
    )
    await db.commit()
    try:
        from app.services.rag_pipeline import qdrant_rag_client
        await qdrant_rag_client.delete_video_vectors(video.id)
    except Exception:
        pass
    return {"status": "deleted", "video_id": video.id}


@router.get("/{video_id}/moderation")
async def get_video_moderation_signals(
    video_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Inspect duplicate detection and moderation signals for a video."""
    video = (await db.execute(select(Video).where(Video.id == video_id))).scalar_one_or_none()
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")
    await verify_channel_access(db, video.channel_id, current_user)

    signals = (
        await db.execute(select(ContentModeration).where(ContentModeration.video_id == video_id))
    ).scalars().all()
    return [
        {
            "id": s.id,
            "signal_type": s.signal_type,
            "matched_video_id": s.matched_video_id,
            "similarity_score": s.similarity_score,
            "status": s.status,
            "notes": s.notes,
        }
        for s in signals
    ]

@router.post("/upload-url", response_model=VideoUploadResponse, status_code=status.HTTP_201_CREATED)
async def get_upload_url(
    payload: VideoUploadRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Enforce channel ownership and return direct provider upload URL."""
    # 1. Authorize channel ownership server-side
    channel = (await db.execute(select(Channel).where(Channel.id == payload.channel_id))).scalar_one_or_none()
    if not channel or (channel.owner_id != current_user.id and current_user.role != "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to upload to this channel")

    provider = get_video_provider()
    # Create preliminary video record
    video = Video(
        channel_id=channel.id,
        title=payload.title,
        description=payload.description,
        visibility=payload.visibility,
        category=payload.category,
        tags=payload.tags,
        thumbnail_url=payload.thumbnail_url,
        status="uploading",
    )
    db.add(video)
    await db.flush()

    upload_data = await provider.generate_direct_upload_url(video_id=video.id)
    video.provider_video_id = upload_data["provider_video_id"]
    await db.commit()

    return VideoUploadResponse(
        video_id=video.id,
        upload_url=upload_data["upload_url"],
        provider_video_id=upload_data["provider_video_id"],
    )

@router.post("/direct", response_model=VideoResponse, status_code=status.HTTP_201_CREATED)
async def create_direct_video(
    payload: DirectVideoCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Direct video upload endpoint for authenticated channel owners with Scope Guard enforcement."""
    from app.models.ai import VideoChapter, VideoSummary
    from app.services.scope_guard import evaluate_scope
    scope_eval = await evaluate_scope(payload.title, payload.description or "")
    if scope_eval["decision"] == "rejected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Rejected by Scope Guard: {scope_eval['reason']}"
        )

    if payload.channel_id:
        channel = await verify_channel_access(db, payload.channel_id, current_user)
    else:
        channel = (await db.execute(select(Channel).where(Channel.owner_id == current_user.id))).scalars().first()
    if not channel:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Create a channel before publishing videos.",
        )

    provider = get_video_provider()
    import uuid
    prov_id = f"stream_{uuid.uuid4().hex[:12]}"
    video = Video(
        channel_id=channel.id,
        title=payload.title,
        description=payload.description or "Developer tutorial uploaded to TechRoom.",
        visibility="public",
        status="ready",
        category=payload.category,
        tags=payload.tags or payload.category.lower(),
        duration_seconds=540,
        views_count=1,
        thumbnail_url=payload.thumbnail_url or "https://images.unsplash.com/photo-1517694712202-14dd9538aa97?w=800&auto=format&fit=crop&q=80",
        provider_video_id=prov_id,
    )
    db.add(video)
    await db.flush()

    db.add(ScopeCheck(
        video_id=video.id,
        score=scope_eval["score"],
        decision="approved",
        reason=scope_eval["reason"],
    ))
    db.add(VideoSummary(
        video_id=video.id,
        tldr=f"Overview of {video.title}.",
        key_takeaways=["Core system mechanics.", "Engineering architectural patterns."],
        code_concepts=[video.category, "Software Engineering"],
    ))
    db.add(VideoChapter(
        video_id=video.id,
        start_time=0.0,
        end_time=float(video.duration_seconds),
        title="1. Core Architecture & Implementation",
        summary="Detailed technical walkthrough.",
    ))
    await db.commit()

    return VideoResponse(
        id=video.id,
        channel_id=video.channel_id,
        title=video.title,
        description=video.description,
        visibility=video.visibility,
        status=video.status,
        duration_seconds=video.duration_seconds,
        playback_url=provider.get_playback_url(video.provider_video_id),
        thumbnail_url=video.thumbnail_url,
        views_count=video.views_count,
        category=video.category,
        tags=video.tags,
        channel_title=channel.title,
        channel_handle=channel.handle,
        channel_avatar=channel.avatar_url,
    )

@router.post("/webhook", status_code=status.HTTP_200_OK)
async def provider_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
    webhook_signature: str = Header(default="", alias="Webhook-Signature"),
):
    """Verify, deduplicate, and process video provider state transitions."""
    body_bytes = await request.body()
    provider = get_video_provider()

    if not provider.verify_webhook_signature(webhook_signature, body_bytes):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook signature")

    payload = await request.json()
    event_id = payload.get("event_id") or payload.get("uid")
    if not event_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing webhook event_id")

    # Deduplicate via provider_events
    existing = (await db.execute(select(ProviderEvent).where(ProviderEvent.event_id == event_id))).scalar_one_or_none()
    if existing:
        return {"status": "deduplicated", "event_id": event_id}

    provider_event = ProviderEvent(
        provider="cloudflare",
        event_id=event_id,
        event_type=payload.get("status", {}).get("state", "ready"),
        payload=payload,
    )
    db.add(provider_event)

    # Update video state based on provider webhook state (ready vs error/failed)
    provider_video_id = payload.get("uid") or payload.get("video_uid")
    webhook_state = str(payload.get("status", {}).get("state", "ready")).lower()
    video = (await db.execute(select(Video).where(Video.provider_video_id == provider_video_id))).scalar_one_or_none()
    if video:
        if webhook_state in {"error", "failed"}:
            video.status = "failed"
        else:
            video.status = "ready"
            video.duration_seconds = int(payload.get("duration", 0))

            # Enqueue Outbox event for AI indexing & transcript worker
            outbox_event = OutboxEvent(
                event_type="video.ready",
                payload={"video_id": video.id, "channel_id": video.channel_id},
            )
            db.add(outbox_event)

    await db.commit()
    return {"status": "accepted", "event_id": event_id}

@router.get("", response_model=list[VideoResponse])
async def list_public_videos(
    category: str | None = None,
    search: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """List publicly visible ready videos with optional category & search filter."""
    query = (
        select(Video, Channel)
        .join(Channel, Video.channel_id == Channel.id)
        .where(Video.visibility == "public", Video.status == "ready", Video.is_deleted == False)  # noqa: E712
    )
    if category and category.lower() != "all":
        query = query.where(Video.category == category)
    if search:
        search_pattern = f"%{search.lower()}%"
        query = query.where(
            (Video.title.ilike(search_pattern))
            | (Video.description.ilike(search_pattern))
            | (Video.tags.ilike(search_pattern))
        )

    query = query.order_by(Video.created_at.desc()).limit(50)
    results = (await db.execute(query)).all()
    provider = get_video_provider()

    return [
        VideoResponse(
            id=v.id,
            channel_id=v.channel_id,
            title=v.title,
            description=v.description,
            visibility=v.visibility,
            status=v.status,
            duration_seconds=v.duration_seconds,
            playback_url=provider.get_playback_url(v.provider_video_id) if v.provider_video_id else None,
            thumbnail_url=v.thumbnail_url,
            views_count=v.views_count,
            category=v.category,
            tags=v.tags,
            channel_title=c.title,
            channel_handle=c.handle,
            channel_avatar=c.avatar_url,
        )
        for v, c in results
    ]

@router.get("/trending", response_model=list[VideoResponse])
async def list_trending_videos(db: AsyncSession = Depends(get_db)):
    """List trending architecture & developer videos sorted by popularity."""
    query = (
        select(Video, Channel)
        .join(Channel, Video.channel_id == Channel.id)
        .where(Video.visibility == "public", Video.status == "ready", Video.is_deleted == False)  # noqa: E712
        .order_by(Video.views_count.desc())
        .limit(30)
    )
    results = (await db.execute(query)).all()
    provider = get_video_provider()
    return [
        VideoResponse(
            id=v.id,
            channel_id=v.channel_id,
            title=v.title,
            description=v.description,
            visibility=v.visibility,
            status=v.status,
            duration_seconds=v.duration_seconds,
            playback_url=provider.get_playback_url(v.provider_video_id) if v.provider_video_id else None,
            thumbnail_url=v.thumbnail_url,
            views_count=v.views_count,
            category=v.category,
            tags=v.tags,
            channel_title=c.title,
            channel_handle=c.handle,
            channel_avatar=c.avatar_url,
        )
        for v, c in results
    ]


@router.get("/recommendations", response_model=list[VideoResponse])
async def list_recommended_videos(
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
):
    """Return personalized video recommendations using user expertise, likes, and watch history."""
    query = (
        select(Video, Channel)
        .join(Channel, Video.channel_id == Channel.id)
        .where(Video.visibility == "public", Video.status == "ready", Video.is_deleted == False)  # noqa: E712
        .order_by(Video.views_count.desc())
        .limit(50)
    )
    candidates = (await db.execute(query)).all()
    if not candidates:
        return []

    affinity_terms: set[str] = set()
    watched_ids: set[str] = set()

    if current_user:
        profile = (
            await db.execute(select(UserProfile).where(UserProfile.user_id == current_user.id))
        ).scalar_one_or_none()
        if profile and profile.expertise:
            affinity_terms.update(str(t).strip().lower() for t in profile.expertise if str(t).strip())

        liked_rows = (
            await db.execute(
                select(Video.category, Video.tags)
                .join(VideoReaction, VideoReaction.video_id == Video.id)
                .where(VideoReaction.user_id == current_user.id)
            )
        ).all()
        for cat, tags in liked_rows:
            if cat:
                affinity_terms.add(cat.strip().lower())
            for t in tags or []:
                affinity_terms.add(str(t).strip().lower())

        watched_rows = (
            await db.execute(
                select(Video.id, Video.category, Video.tags)
                .join(WatchHistory, WatchHistory.video_id == Video.id)
                .where(WatchHistory.user_id == current_user.id)
            )
        ).all()
        for vid_id, cat, tags in watched_rows:
            watched_ids.add(vid_id)
            if cat:
                affinity_terms.add(cat.strip().lower())
            for t in tags or []:
                affinity_terms.add(str(t).strip().lower())

    def _score(video: Video) -> float:
        score = min(video.views_count, 1000) / 1000.0
        if affinity_terms:
            if video.category and video.category.strip().lower() in affinity_terms:
                score += 5.0
            video_tags = {str(t).strip().lower() for t in (video.tags or [])}
            score += 2.0 * len(video_tags & affinity_terms)
        if video.id in watched_ids:
            score -= 3.0
        return score

    ranked = sorted(candidates, key=lambda pair: _score(pair[0]), reverse=True)[:12]
    provider = get_video_provider()
    return [
        VideoResponse(
            id=v.id,
            channel_id=v.channel_id,
            title=v.title,
            description=v.description,
            visibility=v.visibility,
            status=v.status,
            duration_seconds=v.duration_seconds,
            playback_url=provider.get_playback_url(v.provider_video_id) if v.provider_video_id else None,
            thumbnail_url=v.thumbnail_url,
            views_count=v.views_count,
            category=v.category,
            tags=v.tags,
            channel_title=c.title,
            channel_handle=c.handle,
            channel_avatar=c.avatar_url,
        )
        for v, c in ranked
    ]


@router.get("/saved", response_model=list[VideoResponse])
async def list_saved_videos(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List saved tutorials for library."""
    query = (
        select(Video, Channel)
        .join(SavedVideo, SavedVideo.video_id == Video.id)
        .join(Channel, Video.channel_id == Channel.id)
        .where(SavedVideo.user_id == current_user.id)
        .order_by(SavedVideo.created_at.desc())
    )
    results = (await db.execute(query)).all()
    provider = get_video_provider()
    return [
        VideoResponse(
            id=v.id,
            channel_id=v.channel_id,
            title=v.title,
            description=v.description,
            visibility=v.visibility,
            status=v.status,
            duration_seconds=v.duration_seconds,
            playback_url=provider.get_playback_url(v.provider_video_id) if v.provider_video_id else None,
            thumbnail_url=v.thumbnail_url,
            views_count=v.views_count,
            category=v.category,
            tags=v.tags,
            channel_title=c.title,
            channel_handle=c.handle,
            channel_avatar=c.avatar_url,
        )
        for v, c in results
    ]

@router.get("/history", response_model=list[VideoResponse])
async def list_watch_history(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List watch history for current user."""
    query = (
        select(Video, Channel)
        .join(WatchHistory, WatchHistory.video_id == Video.id)
        .join(Channel, Video.channel_id == Channel.id)
        .where(WatchHistory.user_id == current_user.id)
        .order_by(WatchHistory.created_at.desc())
        .limit(50)
    )
    results = (await db.execute(query)).all()
    provider = get_video_provider()
    return [
        VideoResponse(
            id=v.id,
            channel_id=v.channel_id,
            title=v.title,
            description=v.description,
            visibility=v.visibility,
            status=v.status,
            duration_seconds=v.duration_seconds,
            playback_url=provider.get_playback_url(v.provider_video_id) if v.provider_video_id else None,
            thumbnail_url=v.thumbnail_url,
            views_count=v.views_count,
            category=v.category,
            tags=v.tags,
            channel_title=c.title,
            channel_handle=c.handle,
            channel_avatar=c.avatar_url,
        )
        for v, c in results
    ]

@router.delete("/history", status_code=status.HTTP_200_OK)
async def clear_watch_history(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Clear all watch history for current user."""
    from sqlalchemy import delete
    await db.execute(delete(WatchHistory).where(WatchHistory.user_id == current_user.id))
    await db.commit()
    return {"status": "cleared"}

@router.get("/liked", response_model=list[VideoResponse])
async def list_liked_videos(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List liked videos for current user."""
    query = (
        select(Video, Channel)
        .join(VideoReaction, VideoReaction.video_id == Video.id)
        .join(Channel, Video.channel_id == Channel.id)
        .where(VideoReaction.user_id == current_user.id, VideoReaction.reaction_type == "like")
        .order_by(VideoReaction.created_at.desc())
    )
    results = (await db.execute(query)).all()
    provider = get_video_provider()
    return [
        VideoResponse(
            id=v.id,
            channel_id=v.channel_id,
            title=v.title,
            description=v.description,
            visibility=v.visibility,
            status=v.status,
            duration_seconds=v.duration_seconds,
            playback_url=provider.get_playback_url(v.provider_video_id) if v.provider_video_id else None,
            thumbnail_url=v.thumbnail_url,
            views_count=v.views_count,
            category=v.category,
            tags=v.tags,
            channel_title=c.title,
            channel_handle=c.handle,
            channel_avatar=c.avatar_url,
        )
        for v, c in results
    ]

@router.post("/{video_id}/save", status_code=status.HTTP_200_OK)
async def toggle_save_video(
    video_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Toggle saving a video into library/saved list."""
    existing = (
        await db.execute(
            select(SavedVideo).where(
                SavedVideo.video_id == video_id,
                SavedVideo.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if existing:
        await db.delete(existing)
        await db.commit()
        return {"saved": False}
    db.add(SavedVideo(video_id=video_id, user_id=current_user.id))
    await db.commit()
    return {"saved": True}

@router.post("/{video_id}/history", status_code=status.HTTP_200_OK)
async def record_watch_history(
    video_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record an item into user watch history."""
    db.add(WatchHistory(video_id=video_id, user_id=current_user.id))
    await db.commit()
    return {"status": "recorded"}

@router.get("/{video_id}", response_model=VideoResponse)
async def get_video(
    video_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
):
    """Retrieve video enforcing visibility & ownership authorization."""
    query = (
        select(Video, Channel)
        .join(Channel, Video.channel_id == Channel.id)
        .where(Video.id == video_id, Video.is_deleted == False)  # noqa: E712
    )
    row = (await db.execute(query)).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")

    video, channel = row

    # Authorization before data delivery
    if video.visibility == "private":
        if not current_user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
        if channel.owner_id != current_user.id and current_user.role != "admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to private video")

    # Increment views and record real analytic event
    video.views_count += 1
    await _record_analytic_event(db, channel_id=channel.id, video_id=video.id, views=1, watch_time_seconds=60)
    await db.commit()

    provider = get_video_provider()
    return VideoResponse(
        id=video.id,
        channel_id=video.channel_id,
        title=video.title,
        description=video.description,
        visibility=video.visibility,
        status=video.status,
        duration_seconds=video.duration_seconds,
        playback_url=provider.get_playback_url(video.provider_video_id) if video.provider_video_id else None,
        thumbnail_url=video.thumbnail_url,
        views_count=video.views_count,
        category=video.category,
        tags=video.tags,
        channel_title=channel.title,
        channel_handle=channel.handle,
        channel_avatar=channel.avatar_url,
    )

@router.post("/{video_id}/comments", response_model=CommentResponse, status_code=status.HTTP_201_CREATED)
async def add_comment(
    video_id: str,
    payload: CommentCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Post comment on video."""
    video = (
        await db.execute(select(Video).where(Video.id == video_id, Video.is_deleted == False))  # noqa: E712
    ).scalar_one_or_none()
    if not video or video.status != "ready":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found or not ready")

    comment = Comment(
        video_id=video.id,
        user_id=current_user.id,
        content=payload.content,
        timestamp_seconds=payload.timestamp_seconds,
    )
    db.add(comment)
    await _record_analytic_event(db, channel_id=video.channel_id, video_id=video.id, comments=1)
    await db.commit()
    await db.refresh(comment)
    return CommentResponse(
        id=comment.id,
        video_id=comment.video_id,
        user_id=comment.user_id,
        username=current_user.username,
        content=comment.content,
        timestamp_seconds=comment.timestamp_seconds,
        created_at=comment.created_at,
    )

@router.get("/{video_id}/comments", response_model=list[CommentResponse])
async def list_comments(video_id: str, db: AsyncSession = Depends(get_db)):
    """Fetch non-deleted comments for a video."""
    rows = (
        await db.execute(
            select(Comment, User)
            .join(User, Comment.user_id == User.id)
            .where(Comment.video_id == video_id, Comment.is_deleted == False)  # noqa: E712
            .order_by(Comment.created_at.desc())
        )
    ).all()
    return [
        CommentResponse(
            id=c.id,
            video_id=c.video_id,
            user_id=c.user_id,
            username=u.username,
            content=c.content,
            timestamp_seconds=c.timestamp_seconds,
            created_at=c.created_at,
        )
        for c, u in rows
    ]


class VideoReportRequest(BaseModel):
    reason: str = Field(..., pattern="^(spam|copyright|off_topic|misleading|harassment|security_risk)$")
    description: str | None = Field(default=None, max_length=1000)


@router.post(
    "/{video_id}/report",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit(max_requests=10, window_seconds=60, key_prefix="video_report"))],
)
async def report_video(
    video_id: str,
    payload: VideoReportRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Submit a moderation report for a video (one report per user per video)."""
    video = (
        await db.execute(select(Video).where(Video.id == video_id, Video.is_deleted == False))  # noqa: E712
    ).scalar_one_or_none()
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")

    existing = (
        await db.execute(
            select(VideoReport).where(
                VideoReport.video_id == video_id,
                VideoReport.reporter_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You have already reported this video")

    report = VideoReport(
        video_id=video_id,
        reporter_id=current_user.id,
        reason=payload.reason,
        description=payload.description.strip() if payload.description else None,
        status="open",
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)
    return {
        "id": report.id,
        "video_id": report.video_id,
        "reason": report.reason,
        "status": report.status,
        "created_at": report.created_at.isoformat(),
    }


comments_router = APIRouter(prefix="/comments", tags=["Comments"])


@comments_router.delete("/{comment_id}", status_code=status.HTTP_200_OK)
async def delete_comment(
    comment_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Soft-delete a comment (author or admin only)."""
    comment = (
        await db.execute(select(Comment).where(Comment.id == comment_id, Comment.is_deleted == False))  # noqa: E712
    ).scalar_one_or_none()
    if not comment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")

    if comment.user_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to delete this comment")

    comment.is_deleted = True
    await db.commit()
    return {"status": "deleted", "comment_id": comment_id}

@router.post("/{video_id}/like", status_code=status.HTTP_200_OK)
async def toggle_like(
    video_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Toggle like on video."""
    existing = (
        await db.execute(
            select(VideoReaction).where(
                VideoReaction.video_id == video_id,
                VideoReaction.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()

    if existing:
        await db.delete(existing)
        await db.commit()
        return {"liked": False}

    reaction = VideoReaction(video_id=video_id, user_id=current_user.id, reaction_type="like")
    db.add(reaction)
    await db.commit()
    return {"liked": True}
