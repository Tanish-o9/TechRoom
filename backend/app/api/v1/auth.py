import base64
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import bearer_scheme, get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import rate_limit
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    get_password_hash,
    verify_password,
)
from app.core.token_revocation import is_jti_revoked, revoke_token_jti
from app.models.user import AuditLog, User, UserProfile
from app.models.video import Channel
from app.schemas.auth import (
    EmailVerifyRequest,
    ForgotPasswordRequest,
    FullProfileResponse,
    ProfileUpdateRequest,
    RefreshTokenRequest,
    ResetPasswordRequest,
    TokenResponse,
    UserLogin,
    UserProfileResponse,
    UserRegister,
)

router = APIRouter(prefix="/auth", tags=["Auth"])

ALLOWED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
MAX_AVATAR_BYTES = 5 * 1024 * 1024  # 5 MB


async def _log_audit(
    db: AsyncSession,
    user_id: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    details: dict | None = None,
    ip_address: str | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=details or {},
            ip_address=ip_address,
        )
    )


@router.post(
    "/register",
    response_model=UserProfileResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit(max_requests=15, window_seconds=60, key_prefix="auth_register"))],
)
async def register(payload: UserRegister, request: Request, db: AsyncSession = Depends(get_db)):
    """Register a new user with default VIEWER role and email verification token."""
    normalized_email = payload.email.strip().lower()
    normalized_username = payload.username.strip().lower()

    query = select(User).where(
        (func.lower(User.email) == normalized_email) | (func.lower(User.username) == normalized_username)
    )
    existing = (await db.execute(query)).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email or username already registered")

    verification_token = secrets.token_urlsafe(32)
    user = User(
        email=normalized_email,
        username=normalized_username,
        hashed_password=get_password_hash(payload.password),
        role=payload.role,
        email_verified=False,
        email_verification_token=verification_token,
    )
    db.add(user)
    await db.flush()

    profile = UserProfile(
        user_id=user.id,
        display_name=normalized_username,
        expertise=[],
        social_links={},
        preferences={"theme": "dark", "email_notifications": True},
    )
    db.add(profile)
    await _log_audit(
        db,
        user_id=user.id,
        action="user.registered",
        resource_type="user",
        resource_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    await db.commit()
    await db.refresh(user)

    return UserProfileResponse(
        id=user.id,
        email=user.email,
        username=user.username,
        role=user.role,
        is_active=user.is_active,
        email_verified=user.email_verified,
        verification_token=verification_token if settings.ENVIRONMENT != "production" else None,
    )


@router.post("/verify-email")
async def verify_email(payload: EmailVerifyRequest, db: AsyncSession = Depends(get_db)):
    """Verify user email address using token."""
    user = (
        await db.execute(select(User).where(User.email_verification_token == payload.token))
    ).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired verification token")

    user.email_verified = True
    user.email_verification_token = None
    await _log_audit(db, user_id=user.id, action="user.email_verified", resource_type="user", resource_id=user.id)
    await db.commit()
    return {"status": "verified", "email_verified": True}


@router.post("/resend-verification")
async def resend_verification(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Regenerate email verification token."""
    if current_user.email_verified:
        return {"status": "already_verified", "email_verified": True}

    token = secrets.token_urlsafe(32)
    current_user.email_verification_token = token
    await db.commit()
    return {
        "status": "sent",
        "verification_token": token if settings.ENVIRONMENT != "production" else None,
    }


@router.post("/forgot-password")
async def forgot_password(payload: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)):
    """Generate a time-limited password reset token."""
    normalized_email = payload.email.strip().lower()
    user = (await db.execute(select(User).where(func.lower(User.email) == normalized_email))).scalar_one_or_none()
    if not user:
        # Return 200 to avoid email enumeration
        return {"status": "if_account_exists_reset_sent"}

    token = secrets.token_urlsafe(32)
    user.password_reset_token = token
    user.password_reset_expires = datetime.now(UTC) + timedelta(hours=1)
    await _log_audit(db, user_id=user.id, action="user.password_reset_requested", resource_type="user", resource_id=user.id)
    await db.commit()
    return {
        "status": "if_account_exists_reset_sent",
        "reset_token": token if settings.ENVIRONMENT != "production" else None,
    }


@router.post("/reset-password")
async def reset_password(payload: ResetPasswordRequest, db: AsyncSession = Depends(get_db)):
    """Reset password using valid reset token."""
    user = (await db.execute(select(User).where(User.password_reset_token == payload.token))).scalar_one_or_none()
    if not user or not user.password_reset_expires:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset token")

    expires = user.password_reset_expires
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    if expires < datetime.now(UTC):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Reset token has expired")

    user.hashed_password = get_password_hash(payload.new_password)
    user.password_reset_token = None
    user.password_reset_expires = None
    await _log_audit(db, user_id=user.id, action="user.password_reset_completed", resource_type="user", resource_id=user.id)
    await db.commit()
    return {"status": "password_updated"}


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit(max_requests=20, window_seconds=60, key_prefix="auth_login"))],
)
async def login(payload: UserLogin, request: Request, db: AsyncSession = Depends(get_db)):
    """Authenticate user with email and password."""
    normalized_email = payload.email.strip().lower()
    query = select(User).where(func.lower(User.email) == normalized_email)
    user = (await db.execute(query)).scalar_one_or_none()

    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account disabled")

    await _log_audit(
        db,
        user_id=user.id,
        action="user.login",
        resource_type="user",
        resource_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    await db.commit()

    return TokenResponse(
        access_token=create_access_token(subject=user.id, role=user.role),
        refresh_token=create_refresh_token(subject=user.id),
    )


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


@router.post("/logout")
async def logout(
    payload: LogoutRequest | None = None,
    token_auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
    db: AsyncSession = Depends(get_db),
):
    """Revoke active access and refresh tokens across all workers."""
    if not token_auth:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authentication credentials")

    access_data = decode_token(token_auth.credentials)
    if not access_data or access_data.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired access token")

    await revoke_token_jti(access_data.get("jti"), access_data.get("exp"))

    if payload and payload.refresh_token:
        refresh_data = decode_token(payload.refresh_token)
        if refresh_data and refresh_data.get("type") == "refresh" and refresh_data.get("sub") == access_data.get("sub"):
            await revoke_token_jti(refresh_data.get("jti"), refresh_data.get("exp"))

    await _log_audit(
        db,
        user_id=access_data.get("sub"),
        action="user.logout",
        resource_type="user",
        resource_id=access_data.get("sub"),
    )
    await db.commit()
    return {"status": "logged_out"}


@router.post("/refresh", response_model=TokenResponse)
async def refresh_tokens(payload: RefreshTokenRequest, db: AsyncSession = Depends(get_db)):
    token_data = decode_token(payload.refresh_token)
    if not token_data or token_data.get("type") != "refresh" or await is_jti_revoked(token_data.get("jti")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked refresh token")

    user_id = token_data.get("sub")
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive or revoked")

    # Single-use refresh token rotation
    await revoke_token_jti(token_data.get("jti"), token_data.get("exp"))

    return TokenResponse(
        access_token=create_access_token(subject=user.id, role=user.role),
        refresh_token=create_refresh_token(subject=user.id),
    )


@router.get("/me", response_model=UserProfileResponse)
async def get_my_profile(current_user: User = Depends(get_current_user)):
    return UserProfileResponse(
        id=current_user.id,
        email=current_user.email,
        username=current_user.username,
        role=current_user.role,
        is_active=current_user.is_active,
        email_verified=current_user.email_verified,
    )


@router.get("/profile", response_model=FullProfileResponse)
async def get_full_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch complete user profile, preferences, and channel ownership status."""
    profile = (await db.execute(select(UserProfile).where(UserProfile.user_id == current_user.id))).scalar_one_or_none()
    if not profile:
        profile = UserProfile(user_id=current_user.id, display_name=current_user.username)
        db.add(profile)
        await db.commit()
        await db.refresh(profile)

    channels_count = (
        await db.execute(select(func.count(Channel.id)).where(Channel.owner_id == current_user.id))
    ).scalar() or 0

    return FullProfileResponse(
        user_id=current_user.id,
        email=current_user.email,
        username=current_user.username,
        role=current_user.role,
        email_verified=current_user.email_verified,
        display_name=profile.display_name,
        bio=profile.bio,
        avatar_url=profile.avatar_url,
        expertise=profile.expertise or [],
        website_url=profile.website_url,
        social_links=profile.social_links or {},
        preferences=profile.preferences or {},
        has_channel=channels_count > 0,
        channels_count=channels_count,
    )


@router.put("/profile", response_model=FullProfileResponse)
async def update_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update user profile information and account preferences."""
    profile = (await db.execute(select(UserProfile).where(UserProfile.user_id == current_user.id))).scalar_one_or_none()
    if not profile:
        profile = UserProfile(user_id=current_user.id)
        db.add(profile)

    if payload.display_name is not None:
        profile.display_name = payload.display_name
    if payload.bio is not None:
        profile.bio = payload.bio
    if payload.avatar_url is not None:
        profile.avatar_url = payload.avatar_url
    if payload.expertise is not None:
        profile.expertise = payload.expertise
    if payload.website_url is not None:
        profile.website_url = payload.website_url
    if payload.social_links is not None:
        profile.social_links = payload.social_links
    if payload.preferences is not None:
        profile.preferences = payload.preferences

    await _log_audit(db, user_id=current_user.id, action="user.profile_updated", resource_type="user_profile", resource_id=current_user.id)
    await db.commit()
    await db.refresh(profile)

    channels_count = (
        await db.execute(select(func.count(Channel.id)).where(Channel.owner_id == current_user.id))
    ).scalar() or 0

    return FullProfileResponse(
        user_id=current_user.id,
        email=current_user.email,
        username=current_user.username,
        role=current_user.role,
        email_verified=current_user.email_verified,
        display_name=profile.display_name,
        bio=profile.bio,
        avatar_url=profile.avatar_url,
        expertise=profile.expertise or [],
        website_url=profile.website_url,
        social_links=profile.social_links or {},
        preferences=profile.preferences or {},
        has_channel=channels_count > 0,
        channels_count=channels_count,
    )


@router.post("/profile/avatar")
async def upload_profile_avatar(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Validate and store user profile picture (PNG/JPEG/WebP, max 5MB)."""
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported image format. Use PNG, JPEG, or WebP.")

    data = await file.read()
    if len(data) > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Avatar exceeds 5 MB limit.")

    encoded = base64.b64encode(data).decode("ascii")
    avatar_data_url = f"data:{file.content_type};base64,{encoded}"

    profile = (await db.execute(select(UserProfile).where(UserProfile.user_id == current_user.id))).scalar_one_or_none()
    if not profile:
        profile = UserProfile(user_id=current_user.id, avatar_url=avatar_data_url)
        db.add(profile)
    else:
        profile.avatar_url = avatar_data_url

    await db.commit()
    return {"avatar_url": avatar_data_url}
