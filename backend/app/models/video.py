from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BaseModel


class Channel(BaseModel):
    """Creator channel representation."""
    __tablename__ = "channels"

    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    handle: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    banner_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    category: Mapped[str] = mapped_column(String(50), default="Engineering")
    creator_display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    expertise: Mapped[list] = mapped_column(JSON, default=list)
    website_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    social_links: Mapped[dict] = mapped_column(JSON, default=dict)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    subscribers_count: Mapped[int] = mapped_column(Integer, default=0)
    published_videos_count: Mapped[int] = mapped_column(Integer, default=0)


class ChannelMember(BaseModel):
    """Authorized channel owners and managers."""
    __tablename__ = "channel_members"
    __table_args__ = (UniqueConstraint("channel_id", "user_id", name="uq_channel_member"),)

    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(30), default="owner")  # owner, manager, editor


class ChannelSetting(BaseModel):
    """Channel configuration, language, and community settings."""
    __tablename__ = "channel_settings"

    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), unique=True, index=True)
    default_visibility: Mapped[str] = mapped_column(String(20), default="public")
    language: Mapped[str] = mapped_column(String(20), default="en")
    allow_comments: Mapped[bool] = mapped_column(Boolean, default=True)
    community_guidelines_accepted: Mapped[bool] = mapped_column(Boolean, default=False)
    preferences: Mapped[dict] = mapped_column(JSON, default=dict)


class Video(BaseModel):
    """Developer video entity with processing lifecycle and duplicate fingerprints."""
    __tablename__ = "videos"

    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(255), index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    visibility: Mapped[str] = mapped_column(String(20), default="public")  # public, unlisted, private
    status: Mapped[str] = mapped_column(String(30), default="uploading", index=True)  # draft, uploading, processing, ready, scheduled, failed
    provider_video_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    thumbnail_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    views_count: Mapped[int] = mapped_column(Integer, default=0)
    category: Mapped[str] = mapped_column(String(50), default="General", index=True)
    tags: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sha256_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    perceptual_fingerprint: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    audio_fingerprint: Mapped[str | None] = mapped_column(String(128), nullable=True)
    duplicate_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    scheduled_publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class VideoAsset(BaseModel):
    """Object storage media asset metadata (no large binaries in DB)."""
    __tablename__ = "video_assets"

    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    asset_type: Mapped[str] = mapped_column(String(30), default="hls_master")  # raw, hls_master, mp4_720p, thumbnail
    storage_key: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str] = mapped_column(String(100), default="video/mp4")
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)


class VideoProcessingJob(BaseModel):
    """Tracks asynchronous transcoding, Whisper transcription, and AI chaptering jobs."""
    __tablename__ = "video_processing_jobs"
    __table_args__ = (UniqueConstraint("video_id", "job_type", name="uq_video_job_type"),)

    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    job_type: Mapped[str] = mapped_column(String(50))  # transcode, whisper_transcript, chapters_summary, duplicate_scan
    status: Mapped[str] = mapped_column(String(30), default="queued")  # queued, running, completed, failed
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class UploadSession(BaseModel):
    """Signed upload session with idempotency and duplicate hash tracking."""
    __tablename__ = "upload_sessions"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    video_id: Mapped[str | None] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), nullable=True, index=True)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    perceptual_fingerprint: Mapped[str | None] = mapped_column(String(128), nullable=True)
    audio_fingerprint: Mapped[str | None] = mapped_column(String(128), nullable=True)
    upload_url: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(30), default="initiated")  # initiated, uploading, completed, failed, expired
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)


class ContentModeration(BaseModel):
    """Moderation and duplicate-detection signals (never auto-rejects solely on title)."""
    __tablename__ = "content_moderation"

    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    signal_type: Mapped[str] = mapped_column(String(50))  # exact_sha256_match, perceptual_similarity, audio_similarity, scope_guard
    matched_video_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    similarity_score: Mapped[float] = mapped_column(Float, default=1.0)
    status: Mapped[str] = mapped_column(String(30), default="flagged")  # flagged, reviewed_ok, removed
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class CreatorAnalytic(BaseModel):
    """Time-bucketed real creator analytics derived from actual platform events."""
    __tablename__ = "creator_analytics"

    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    video_id: Mapped[str | None] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), nullable=True, index=True)
    date_bucket: Mapped[str] = mapped_column(String(20), index=True)  # YYYY-MM-DD
    views: Mapped[int] = mapped_column(Integer, default=0)
    watch_time_seconds: Mapped[int] = mapped_column(Integer, default=0)
    likes: Mapped[int] = mapped_column(Integer, default=0)
    comments: Mapped[int] = mapped_column(Integer, default=0)
    subscribers_gained: Mapped[int] = mapped_column(Integer, default=0)
