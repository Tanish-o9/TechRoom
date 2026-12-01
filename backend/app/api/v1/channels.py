from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_optional_current_user
from app.core.database import get_db
from app.models.social import ChannelSubscription, Notification, Playlist
from app.models.user import AuditLog, User
from app.models.video import Channel, ChannelMember, ChannelSetting, Video
from app.schemas.video import ChannelCreate, ChannelResponse, ChannelUpdate, VideoResponse
from app.services.video_provider import get_video_provider

router = APIRouter(prefix="/channels", tags=["Channels"])


async def verify_channel_access(db: AsyncSession, channel_id: str, user: User) -> Channel:
    """Verify user is authorized owner or manager of the channel."""
    channel = (await db.execute(select(Channel).where(Channel.id == channel_id))).scalar_one_or_none()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    if user.role == "admin" or channel.owner_id == user.id:
        return channel

    member = (
        await db.execute(
            select(ChannelMember).where(
                ChannelMember.channel_id == channel_id,
                ChannelMember.user_id == user.id,
                ChannelMember.role.in_(["owner", "manager"]),
            )
        )
    ).scalar_one_or_none()
    if not member:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to manage this channel")
    return channel


@router.get("/check-handle/{handle}")
async def check_handle_availability(handle: str, db: AsyncSession = Depends(get_db)):
    """Check if a channel handle is unique and available."""
    normalized = handle.strip().lower().lstrip("@")
    existing = (
        await db.execute(select(Channel).where(func.lower(Channel.handle) == normalized))
    ).scalar_one_or_none()
    return {"handle": normalized, "available": existing is None}


@router.get("/me", response_model=list[ChannelResponse])
async def list_my_channels(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List channels owned or managed by the authenticated user."""
    member_channel_ids = (
        await db.execute(select(ChannelMember.channel_id).where(ChannelMember.user_id == current_user.id))
    ).scalars().all()

    channels = (
        await db.execute(
            select(Channel).where(
                (Channel.owner_id == current_user.id) | (Channel.id.in_(member_channel_ids))
            )
        )
    ).scalars().all()
    return channels


@router.post("", response_model=ChannelResponse, status_code=status.HTTP_201_CREATED)
async def create_channel(
    payload: ChannelCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new developer creator channel via the onboarding wizard."""
    if not payload.community_guidelines_accepted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You must accept the TechRoom Creator Guidelines to create a channel.",
        )

    normalized_handle = payload.handle.strip().lower().lstrip("@")
    existing = (
        await db.execute(select(Channel).where(func.lower(Channel.handle) == normalized_handle))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Channel handle is already taken")

    channel = Channel(
        owner_id=current_user.id,
        handle=normalized_handle,
        title=payload.title.strip(),
        description=payload.description,
        avatar_url=payload.avatar_url,
        banner_url=payload.banner_url,
        category=payload.category,
        creator_display_name=payload.creator_display_name or current_user.username,
        expertise=payload.expertise,
        website_url=payload.website_url,
        social_links=payload.social_links,
    )
    db.add(channel)
    await db.flush()

    db.add(ChannelMember(channel_id=channel.id, user_id=current_user.id, role="owner"))
    db.add(
        ChannelSetting(
            channel_id=channel.id,
            default_visibility=payload.default_visibility,
            language=payload.language,
            allow_comments=payload.allow_comments,
            community_guidelines_accepted=payload.community_guidelines_accepted,
        )
    )

    # Enable creator permissions while preserving viewer functionality
    if current_user.role in ("viewer", "developer"):
        current_user.role = "creator"

    db.add(
        AuditLog(
            user_id=current_user.id,
            action="channel.created",
            resource_type="channel",
            resource_id=channel.id,
            details={"handle": normalized_handle},
        )
    )
    await db.commit()
    await db.refresh(channel)
    return channel


@router.put("/{channel_id}", response_model=ChannelResponse)
async def update_channel(
    channel_id: str,
    payload: ChannelUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update channel metadata (authorized owners/managers only)."""
    channel = await verify_channel_access(db, channel_id, current_user)

    for field in (
        "title",
        "description",
        "avatar_url",
        "banner_url",
        "category",
        "creator_display_name",
        "expertise",
        "website_url",
        "social_links",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(channel, field, val)

    db.add(
        AuditLog(
            user_id=current_user.id,
            action="channel.updated",
            resource_type="channel",
            resource_id=channel.id,
        )
    )
    await db.commit()
    await db.refresh(channel)
    return channel


@router.post("/{channel_id}/subscribe")
async def toggle_subscribe(
    channel_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Subscribe or unsubscribe from a channel with DB-level unique constraint."""
    channel = (await db.execute(select(Channel).where(Channel.id == channel_id))).scalar_one_or_none()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    existing = (
        await db.execute(
            select(ChannelSubscription).where(
                ChannelSubscription.channel_id == channel_id,
                ChannelSubscription.subscriber_id == current_user.id,
            )
        )
    ).scalar_one_or_none()

    if existing:
        await db.delete(existing)
        channel.subscribers_count = max(0, (channel.subscribers_count or 0) - 1)
        subscribed = False
    else:
        db.add(ChannelSubscription(channel_id=channel_id, subscriber_id=current_user.id))
        channel.subscribers_count = (channel.subscribers_count or 0) + 1
        subscribed = True
        if channel.owner_id != current_user.id:
            db.add(
                Notification(
                    user_id=channel.owner_id,
                    title="New Channel Subscriber",
                    message=f"@{current_user.username} subscribed to {channel.title}.",
                    link_url=f"/channel/{channel.handle}",
                )
            )

    await db.commit()
    return {"subscribed": subscribed, "subscribers_count": channel.subscribers_count}


@router.get("/{handle}")
async def get_channel_by_handle(
    handle: str,
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Public channel page endpoint with videos, popular uploads, playlists, and subscription state."""
    normalized = handle.strip().lower().lstrip("@")
    channel = (
        await db.execute(select(Channel).where(func.lower(Channel.handle) == normalized))
    ).scalar_one_or_none()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    videos_rows = (
        await db.execute(
            select(Video)
            .where(
                Video.channel_id == channel.id,
                Video.visibility == "public",
                Video.status == "ready",
                Video.is_deleted == False,  # noqa: E712
            )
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
            channel_title=channel.title,
            channel_handle=channel.handle,
            channel_avatar=channel.avatar_url,
            duplicate_flag=v.duplicate_flag,
            created_at=v.created_at,
        )
        for v in videos_rows
    ]

    popular_videos = sorted(videos, key=lambda x: x.views_count, reverse=True)[:5]

    playlists_rows = (
        await db.execute(
            select(Playlist).where(Playlist.channel_id == channel.id, Playlist.visibility == "public")
        )
    ).scalars().all()

    is_subscribed = False
    if current_user:
        sub = (
            await db.execute(
                select(ChannelSubscription).where(
                    ChannelSubscription.channel_id == channel.id,
                    ChannelSubscription.subscriber_id == current_user.id,
                )
            )
        ).scalar_one_or_none()
        is_subscribed = sub is not None

    return {
        "id": channel.id,
        "owner_id": channel.owner_id,
        "handle": channel.handle,
        "title": channel.title,
        "description": channel.description,
        "avatar_url": channel.avatar_url,
        "banner_url": channel.banner_url,
        "category": channel.category,
        "creator_display_name": channel.creator_display_name,
        "expertise": channel.expertise or [],
        "website_url": channel.website_url,
        "social_links": channel.social_links or {},
        "is_verified": channel.is_verified,
        "subscribers_count": channel.subscribers_count,
        "published_videos_count": len(videos),
        "created_at": channel.created_at,
        "is_subscribed": is_subscribed,
        "videos": videos,
        "popular_videos": popular_videos,
        "playlists": [
            {"id": p.id, "title": p.title, "description": p.description} for p in playlists_rows
        ],
    }
