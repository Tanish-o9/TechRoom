from pydantic import BaseModel, EmailStr, Field


class UserRegister(BaseModel):
    email: EmailStr
    username: str = Field(min_length=3, max_length=50, pattern="^[a-zA-Z0-9_-]+$")
    password: str = Field(min_length=8)
    role: str = Field(default="viewer", pattern="^(viewer|developer|creator|admin)$")


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class UserProfileResponse(BaseModel):
    id: str
    email: str
    username: str
    role: str
    is_active: bool
    email_verified: bool = False
    verification_token: str | None = None


class EmailVerifyRequest(BaseModel):
    token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8)


class ProfileUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    bio: str | None = Field(default=None, max_length=2000)
    avatar_url: str | None = Field(default=None, max_length=500)
    expertise: list[str] | None = None
    website_url: str | None = Field(default=None, max_length=500)
    social_links: dict[str, str] | None = None
    preferences: dict[str, str | bool] | None = None


class FullProfileResponse(BaseModel):
    user_id: str
    email: str
    username: str
    role: str
    email_verified: bool
    display_name: str | None = None
    bio: str | None = None
    avatar_url: str | None = None
    expertise: list[str] = []
    website_url: str | None = None
    social_links: dict[str, str] = {}
    preferences: dict[str, str | bool] = {}
    has_channel: bool = False
    channels_count: int = 0
