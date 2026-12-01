from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.social import Playlist, PlaylistVideo
from app.models.user import User
from app.models.video import Channel, Video
from app.schemas.video import PlaylistCreate, VideoResponse
from app.services.video_provider import get_video_provider

router = APIRouter(prefix="/playlists", tags=["Playlists"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_playlist(
    payload: PlaylistCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a user or channel playlist."""
    if payload.channel_id:
        channel = (await db.execute(select(Channel).where(Channel.id == payload.channel_id))).scalar_one_or_none()
        if not channel or (channel.owner_id != current_user.id and current_user.role != "admin"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized for this channel")

    playlist = Playlist(
        user_id=current_user.id,
        channel_id=payload.channel_id,
        title=payload.title.strip(),
        description=payload.description,
        visibility=payload.visibility,
    )
    db.add(playlist)
    await db.commit()
    await db.refresh(playlist)
    return {
        "id": playlist.id,
        "user_id": playlist.user_id,
        "channel_id": playlist.channel_id,
        "title": playlist.title,
        "description": playlist.description,
        "visibility": playlist.visibility,
        "video_count": 0,
    }


@router.get("/me")
async def list_my_playlists(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List playlists created by the authenticated user."""
    playlists = (
        await db.execute(select(Playlist).where(Playlist.user_id == current_user.id).order_by(Playlist.created_at.desc()))
    ).scalars().all()

    result = []
    for p in playlists:
        count = (
            await db.execute(select(func.count(PlaylistVideo.id)).where(PlaylistVideo.playlist_id == p.id))
        ).scalar() or 0
        result.append(
            {
                "id": p.id,
                "title": p.title,
                "description": p.description,
                "visibility": p.visibility,
                "channel_id": p.channel_id,
                "video_count": count,
            }
        )
    return result


@router.post("/{playlist_id}/videos", status_code=status.HTTP_201_CREATED)
async def add_video_to_playlist(
    playlist_id: str,
    video_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Add a video to a playlist (enforces unique playlist-video constraint)."""
    playlist = (await db.execute(select(Playlist).where(Playlist.id == playlist_id))).scalar_one_or_none()
    if not playlist or (playlist.user_id != current_user.id and current_user.role != "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to modify this playlist")

    video = (await db.execute(select(Video).where(Video.id == video_id, Video.is_deleted == False))).scalar_one_or_none()  # noqa: E712
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")

    existing = (
        await db.execute(
            select(PlaylistVideo).where(
                PlaylistVideo.playlist_id == playlist_id,
                PlaylistVideo.video_id == video_id,
            )
        )
    ).scalar_one_or_none()
    if existing:
        return {"status": "already_in_playlist", "playlist_id": playlist_id, "video_id": video_id}

    pos = (
        await db.execute(select(func.count(PlaylistVideo.id)).where(PlaylistVideo.playlist_id == playlist_id))
    ).scalar() or 0
    pv = PlaylistVideo(playlist_id=playlist_id, video_id=video_id, position=pos)
    db.add(pv)
    await db.commit()
    return {"status": "added", "playlist_id": playlist_id, "video_id": video_id, "position": pos}


@router.delete("/{playlist_id}/videos/{video_id}")
async def remove_video_from_playlist(
    playlist_id: str,
    video_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Remove a video from a playlist."""
    playlist = (await db.execute(select(Playlist).where(Playlist.id == playlist_id))).scalar_one_or_none()
    if not playlist or (playlist.user_id != current_user.id and current_user.role != "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    pv = (
        await db.execute(
            select(PlaylistVideo).where(
                PlaylistVideo.playlist_id == playlist_id,
                PlaylistVideo.video_id == video_id,
            )
        )
    ).scalar_one_or_none()
    if pv:
        await db.delete(pv)
        await db.commit()
    return {"status": "removed"}


@router.get("/{playlist_id}")
async def get_playlist(playlist_id: str, db: AsyncSession = Depends(get_db)):
    """Get playlist details and ordered videos."""
    playlist = (await db.execute(select(Playlist).where(Playlist.id == playlist_id))).scalar_one_or_none()
    if not playlist:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Playlist not found")

    rows = (
        await db.execute(
            select(Video, Channel)
            .join(PlaylistVideo, PlaylistVideo.video_id == Video.id)
            .join(Channel, Video.channel_id == Channel.id)
            .where(PlaylistVideo.playlist_id == playlist_id, Video.is_deleted == False)  # noqa: E712
            .order_by(PlaylistVideo.position.asc())
        )
    ).all()
    provider = get_video_provider()

    return {
        "id": playlist.id,
        "title": playlist.title,
        "description": playlist.description,
        "visibility": playlist.visibility,
        "videos": [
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
            for v, c in rows
        ],
    }
