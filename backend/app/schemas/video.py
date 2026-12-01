from datetime import datetime

from pydantic import BaseModel, Field


class ChannelCreate(BaseModel):
    handle: str = Field(min_length=3, max_length=50, pattern="^[a-zA-Z0-9_-]+$")
    title: str = Field(min_length=2, max_length=150)
    description: str | None = None
    avatar_url: str | None = None
    banner_url: str | None = None
    category: str = "Engineering"
    creator_display_name: str | None = None
    expertise: list[str] = Field(default_factory=list)
    website_url: str | None = None
    social_links: dict[str, str] = Field(default_factory=dict)
    default_visibility: str = Field(default="public", pattern="^(public|unlisted|private)$")
    language: str = "en"
    allow_comments: bool = True
    community_guidelines_accepted: bool = True


class ChannelUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    avatar_url: str | None = None
    banner_url: str | None = None
    category: str | None = None
    creator_display_name: str | None = None
    expertise: list[str] | None = None
    website_url: str | None = None
    social_links: dict[str, str] | None = None


class ChannelResponse(BaseModel):
    id: str
    owner_id: str
    handle: str
    title: str
    description: str | None
    avatar_url: str | None = None
    banner_url: str | None = None
    category: str = "Engineering"
    creator_display_name: str | None = None
    expertise: list[str] = Field(default_factory=list)
    website_url: str | None = None
    social_links: dict[str, str] = Field(default_factory=dict)
    is_verified: bool = False
    subscribers_count: int = 0
    published_videos_count: int = 0
    created_at: datetime | None = None


class VideoUploadRequest(BaseModel):
    channel_id: str
    title: str = Field(min_length=3, max_length=255)
    description: str | None = None
    visibility: str = Field(default="public", pattern="^(public|unlisted|private)$")
    category: str = "General"
    tags: str | None = None
    thumbnail_url: str | None = None


class UploadSessionCreateRequest(BaseModel):
    channel_id: str
    title: str = Field(min_length=3, max_length=255)
    description: str | None = None
    visibility: str = Field(default="public", pattern="^(public|unlisted|private)$")
    category: str = "System Design"
    tags: str | None = None
    thumbnail_url: str | None = None
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = "video/mp4"
    file_size_bytes: int = Field(gt=0)
    sha256_hash: str | None = Field(default=None, min_length=64, max_length=64)
    perceptual_fingerprint: str | None = None
    audio_fingerprint: str | None = None
    idempotency_key: str | None = None


class UploadSessionCompleteRequest(BaseModel):
    duration_seconds: int = Field(default=300, ge=0)
    publish_mode: str = Field(default="publish", pattern="^(publish|draft|schedule)$")
    scheduled_publish_at: datetime | None = None


class VideoUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = None
    visibility: str | None = Field(default=None, pattern="^(public|unlisted|private)$")
    status: str | None = Field(default=None, pattern="^(draft|ready|scheduled)$")
    category: str | None = None
    tags: str | None = None
    thumbnail_url: str | None = None
    scheduled_publish_at: datetime | None = None


class DirectVideoCreateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str | None = None
    category: str = "System Design"
    tags: str | None = None
    thumbnail_url: str | None = None
    channel_id: str | None = None


class VideoUploadResponse(BaseModel):
    video_id: str
    upload_url: str
    provider_video_id: str


class VideoResponse(BaseModel):
    id: str
    channel_id: str
    title: str
    description: str | None
    visibility: str
    status: str
    duration_seconds: int
    playback_url: str | None = None
    thumbnail_url: str | None = None
    views_count: int = 0
    category: str = "General"
    tags: str | None = None
    channel_title: str | None = None
    channel_handle: str | None = None
    channel_avatar: str | None = None
    duplicate_flag: bool = False
    scheduled_publish_at: datetime | None = None
    created_at: datetime | None = None


class CommentCreate(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    timestamp_seconds: int | None = None


class CommentResponse(BaseModel):
    id: str
    video_id: str
    user_id: str
    username: str | None = None
    content: str
    timestamp_seconds: int | None
    created_at: datetime | None = None


class PlaylistCreate(BaseModel):
    title: str = Field(min_length=2, max_length=150)
    description: str | None = None
    visibility: str = Field(default="public", pattern="^(public|unlisted|private)$")
    channel_id: str | None = None
