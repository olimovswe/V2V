from enum import Enum
from typing import Literal
from uuid import UUID

import re
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


class VoicePersona(str, Enum):
    male = "male"
    female = "female"
    child = "child"
    male_deep = "male-deep"
    female_warm = "female-warm"
    narrator = "narrator"


YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
YOUTUBE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")


def youtube_video_id(url: str) -> str:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("YouTube URL port noto'g'ri") from exc
    if (
        parsed.scheme != "https"
        or host not in YOUTUBE_HOSTS
        or port not in (None, 443)
        or parsed.username
        or parsed.password
    ):
        raise ValueError("Faqat HTTPS YouTube havolalarini yuborish mumkin")

    if host == "youtu.be":
        candidate = parsed.path.strip("/").split("/", 1)[0]
    else:
        parts = [part for part in parsed.path.split("/") if part]
        candidate = parse_qs(parsed.query).get("v", [""])[0]
        if not candidate and len(parts) >= 2 and parts[0] in {"embed", "shorts", "live"}:
            candidate = parts[1]

    if not YOUTUBE_ID_PATTERN.fullmatch(candidate):
        raise ValueError("YouTube video ID noto'g'ri")
    return candidate


class DubJobOptions(BaseModel):
    target_lang: Literal["uz"] = "uz"
    voice_persona: VoicePersona = VoicePersona.narrator
    resolution: Literal["720p", "1080p"] = "1080p"


class DubJobCreate(DubJobOptions):
    source_url: HttpUrl

    @field_validator("source_url")
    @classmethod
    def validate_youtube_source(cls, value: HttpUrl) -> HttpUrl:
        youtube_video_id(str(value))
        return value


class DubJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: Literal["queued", "processing", "ready", "failed"]
    progress_pct: int = Field(ge=0, le=100)
    video_duration_sec: int | None = None
    output_video_url: str | None = None
    hls_manifest_url: str | None = None
    estimated_cost_usd: float | None = None
    error_message: str | None = None


class UserResponse(BaseModel):
    id: UUID
    email: str | None
    telegram_username: str | None = None
    role: Literal["user", "admin"]
    free_seconds_left: int
    created_at: datetime


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("Email manzili noto'g'ri")
        return normalized


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class AuthResponse(BaseModel):
    user: UserResponse


class QuotaAdjustmentRequest(BaseModel):
    seconds: int = Field(ge=1, le=100_000)
    reason: str = Field(min_length=5, max_length=500)


class CreditAdjustmentRequest(BaseModel):
    coins: int = Field(ge=1, le=1_666)
    operation: Literal["add", "subtract"] = "add"
    reason: str = Field(min_length=5, max_length=500)


class AdminUserStatusRequest(BaseModel):
    is_active: bool
    reason: str = Field(min_length=5, max_length=500)


class AdminUserRoleRequest(BaseModel):
    role: Literal["user", "admin"]
    reason: str = Field(min_length=5, max_length=500)


class AdminJobResponse(DubJobResponse):
    owner_email: str
    source_video_id: str
    created_at: datetime


class AdminUserResponse(UserResponse):
    is_active: bool


class AdminUserDetailResponse(AdminUserResponse):
    total_jobs: int = Field(ge=0)
    ready_jobs: int = Field(ge=0)
    failed_jobs: int = Field(ge=0)