from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl


class VoicePersona(str, Enum):
    male = "male"
    female = "female"
    child = "child"
    male_deep = "male-deep"
    female_warm = "female-warm"
    narrator = "narrator"


class DubJobCreate(BaseModel):
    source_url: HttpUrl
    target_lang: Literal["uz"] = "uz"
    voice_persona: VoicePersona = VoicePersona.narrator
    resolution: Literal["720p", "1080p"] = "1080p"


class DubJobResponse(BaseModel):
    id: UUID
    status: Literal["queued", "processing", "ready", "failed"]
    progress_pct: int = Field(ge=0, le=100)
    video_duration_sec: int | None = None
    output_video_url: str | None = None
    hls_manifest_url: str | None = None
    estimated_cost_usd: float | None = None
    error_message: str | None = None