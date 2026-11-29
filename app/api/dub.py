import asyncio
import hashlib
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal, get_session
from app.core.config import settings
from app.core.security import get_current_user, require_csrf
from app.models.db import DubJob, User, Video
from app.models.schemas import (
    DubJobCreate,
    DubJobOptions,
    DubJobResponse,
    VoicePersona,
    youtube_video_id,
)
from app.services.media import MediaService
from app.services.pipeline import run_dubbing_pipeline

router = APIRouter(prefix="/api/v1", tags=["dubbing"])
UPLOAD_ROOT = Path("temp_media/uploads")


def require_gemini_api_key() -> None:
    if not settings.gemini_api_key.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Gemini dubbing sozlanmagan. Serverda GEMINI_API_KEY ni sozlab, ilovani qayta ishga tushirish kerak.",
        )


VOICE_PRESETS: dict[VoicePersona, dict[str, str]] = {
    VoicePersona.narrator: {"voice": "Kore", "style": "warm and clear narrator"},
    VoicePersona.male: {"voice": "Puck", "style": "natural Uzbek adult male"},
    VoicePersona.female: {"voice": "Kore", "style": "natural Uzbek adult female"},
    VoicePersona.child: {"voice": "Leda", "style": "bright and natural Uzbek child"},
    VoicePersona.male_deep: {"voice": "Charon", "style": "deep and confident Uzbek adult male"},
    VoicePersona.female_warm: {"voice": "Zephyr", "style": "warm and expressive Uzbek adult female"},
}


def _response(job: DubJob) -> DubJobResponse:
    match job.status:
        case "queued":
            status_value = "queued"
        case "processing":
            status_value = "processing"
        case "ready":
            status_value = "ready"
        case "failed":
            status_value = "failed"
        case _:
            raise RuntimeError(f"Unknown dubbing job status: {job.status}")
    return DubJobResponse(
        id=job.id,
        status=status_value,
        progress_pct=job.progress_pct,
        video_duration_sec=job.video_duration_sec,
        output_video_url=job.output_video_url,
        estimated_cost_usd=job.estimated_cost_usd,
        error_message=job.error_message,
    )


async def _get_owned_job(session: AsyncSession, job_id: UUID, user: User) -> DubJob:
    job = await session.scalar(select(DubJob).where(DubJob.id == job_id))
    if job is None or (job.user_id != user.id and user.role != "admin"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dub job not found")
    return job


async def _get_or_create_video(session: AsyncSession, external_id: str) -> Video:
    values = {
        "id": uuid4(),
        "source_type": "youtube",
        "external_id": external_id,
        "duration_sec": 0,
        "status": "pending",
    }
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        statement = pg_insert(Video).values(**values).on_conflict_do_nothing(
            index_elements=["source_type", "external_id"]
        )
        await session.execute(statement)
    elif dialect == "sqlite":
        statement = sqlite_insert(Video).values(**values).on_conflict_do_nothing(
            index_elements=["source_type", "external_id"]
        )
        await session.execute(statement)
    else:
        existing = await session.scalar(
            select(Video).where(Video.source_type == "youtube", Video.external_id == external_id)
        )
        if existing is not None:
            return existing
        session.add(Video(**values))
        await session.flush()

    video = await session.scalar(
        select(Video).where(Video.source_type == "youtube", Video.external_id == external_id)
    )
    if video is None:
        raise RuntimeError("Video row could not be created")
    return video


@router.post(
    "/dub/jobs",
    response_model=DubJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_csrf)],
)
async def create_dub_job(
    payload: DubJobCreate,
    background_tasks: BackgroundTasks,
    _: None = Depends(require_gemini_api_key),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> DubJobResponse:
    external_id = youtube_video_id(str(payload.source_url))
    video = await _get_or_create_video(session, external_id)
    job = DubJob(
        id=uuid4(),
        user_id=user.id,
        video_id=video.id,
        target_lang=payload.target_lang,
        voice_persona=payload.voice_persona.value,
        resolution=payload.resolution,
        status="queued",
        progress_pct=0,
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)
    background_tasks.add_task(
        run_dubbing_pipeline,
        job.id,
        payload,
        voice_preset=VOICE_PRESETS[payload.voice_persona],
    )
    return _response(job)


@router.post(
    "/dub/uploads",
    response_model=DubJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_csrf)],
)
async def upload_dub_job(
    request: Request,
    background_tasks: BackgroundTasks,
    _: None = Depends(require_gemini_api_key),
    target_lang: Literal["uz"] = Query(default="uz"),
    voice_persona: VoicePersona = Query(default=VoicePersona.narrator),
    resolution: Literal["720p", "1080p"] = Query(default="1080p"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> DubJobResponse:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "video/mp4":
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Faqat MP4 video qabul qilinadi")

    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    temporary_path = UPLOAD_ROOT / f"{uuid4()}.upload"
    final_path: Path | None = None
    created_final_path = False
    digest = hashlib.sha256()
    total_bytes = 0
    file_header = bytearray()
    try:
        with temporary_path.open("xb") as output:
            async for chunk in request.stream():
                if not chunk:
                    continue
                total_bytes += len(chunk)
                if total_bytes > settings.max_upload_size_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail="Yuklangan video ruxsat etilgan hajmdan katta",
                    )
                if len(file_header) < 12:
                    file_header.extend(chunk[: 12 - len(file_header)])
                digest.update(chunk)
                output.write(chunk)

        if total_bytes == 0 or len(file_header) < 12 or file_header[4:8] != b"ftyp":
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Yaroqli MP4 fayl yubor")

        try:
            metadata = await MediaService().get_local_video_metadata(temporary_path)
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="MP4 video o'qilmadi yoki 15 daqiqadan uzun",
            ) from exc

        external_id = digest.hexdigest()
        final_path = UPLOAD_ROOT / f"{external_id}.mp4"
        if final_path.exists():
            temporary_path.unlink()
        else:
            temporary_path.replace(final_path)
            created_final_path = True

        if user.free_seconds_left < metadata["duration_sec"]:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail="Bepul kvota yetarli emas",
            )

        video = await session.scalar(
            select(Video).where(Video.source_type == "upload", Video.external_id == external_id)
        )
        if video is None:
            video = Video(
                id=uuid4(),
                source_type="upload",
                external_id=external_id,
                duration_sec=metadata["duration_sec"],
                status="pending",
            )
            session.add(video)
            await session.flush()

        options = DubJobOptions(
            target_lang=target_lang,
            voice_persona=voice_persona,
            resolution=resolution,
        )
        job = DubJob(
            id=uuid4(),
            user_id=user.id,
            video_id=video.id,
            target_lang=options.target_lang,
            voice_persona=options.voice_persona.value,
            resolution=options.resolution,
            status="queued",
            progress_pct=0,
        )
        session.add(job)
        await session.commit()
        await session.refresh(job)
        background_tasks.add_task(
            run_dubbing_pipeline,
            job.id,
            options,
            voice_preset=VOICE_PRESETS[options.voice_persona],
            source_path=final_path,
        )
        return _response(job)
    except Exception:
        if created_final_path and final_path is not None:
            final_path.unlink(missing_ok=True)
        raise
    finally:
        temporary_path.unlink(missing_ok=True)


@router.get("/dub/jobs", response_model=list[DubJobResponse])
async def list_my_jobs(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[DubJobResponse]:
    jobs = (
        await session.scalars(
            select(DubJob)
            .where(DubJob.user_id == user.id)
            .order_by(DubJob.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return [_response(job) for job in jobs]


@router.get("/dub/jobs/{job_id}", response_model=DubJobResponse)
async def get_dub_job(
    job_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> DubJobResponse:
    return _response(await _get_owned_job(session, job_id, user))


@router.get("/dub/jobs/{job_id}/stream")
async def stream_dub_job(
    job_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    await _get_owned_job(session, job_id, user)
    last_snapshot = ""

    async def event_generator():
        nonlocal last_snapshot
        heartbeat = 0
        while True:
            async with AsyncSessionLocal() as stream_session:
                job = await stream_session.scalar(select(DubJob).where(DubJob.id == job_id))
                if job is None:
                    break
                snapshot = _response(job)
                data = snapshot.model_dump_json()
                if data != last_snapshot:
                    yield f"data: {data}\n\n"
                    last_snapshot = data
                    heartbeat = 0
                elif heartbeat >= 14:
                    yield ": keep-alive\n\n"
                    heartbeat = 0
                if snapshot.status in ("ready", "failed"):
                    break
            await asyncio.sleep(1.0)
            heartbeat += 1

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.get("/dub/voices")
async def list_voice_presets() -> dict[str, dict[str, str]]:
    return {persona.value: preset for persona, preset in VOICE_PRESETS.items()}
