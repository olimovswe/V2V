import asyncio
import hashlib
import logging
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.db import DubJob, User, Video
from app.models.schemas import DubJobCreate, DubJobOptions, DubJobResponse, VoicePersona
from app.services.gemini_dubbing import GeminiConfigurationError, GeminiDubbingService
from app.services.media import MediaService

MEDIA_ROOT = Path("temp_media")
_video_cache: dict[tuple[str, str, str, str, str], tuple[str, int, str]] = {}
logger = logging.getLogger(__name__)
AUTO_VOICE_PRESETS = {
    "male": {"voice": "Puck", "style": "natural Uzbek adult male"},
    "female": {"voice": "Kore", "style": "natural Uzbek adult female"},
}


class QuotaExceededError(RuntimeError):
    pass


async def _update_job(
    job_id: UUID,
    jobs_store: dict[UUID, DubJobResponse] | None,
    **updates,
) -> None:
    if jobs_store is not None:
        job = jobs_store[job_id]
        for key, value in updates.items():
            setattr(job, key, value)
        return

    async with AsyncSessionLocal() as session:
        job = await session.get(DubJob, job_id)
        if job is None:
            raise RuntimeError("Dubbing job not found")
        for key, value in updates.items():
            setattr(job, key, value)
        await session.commit()


async def _reserve_quota(job_id: UUID, seconds: int) -> None:
    async with AsyncSessionLocal() as session:
        async with session.begin():
            job = await session.scalar(select(DubJob).where(DubJob.id == job_id).with_for_update())
            if job is None:
                raise RuntimeError("Dubbing job not found")
            user = await session.scalar(select(User).where(User.id == job.user_id).with_for_update())
            if user is None:
                raise RuntimeError("Dubbing user not found")
            if user.free_seconds_left < seconds:
                raise QuotaExceededError("Bepul kvota yetarli emas")
            user.free_seconds_left -= seconds
            job.charged_seconds = seconds
            job.quota_refunded = False


async def _refund_quota(job_id: UUID) -> None:
    async with AsyncSessionLocal() as session:
        async with session.begin():
            job = await session.scalar(select(DubJob).where(DubJob.id == job_id).with_for_update())
            if job is None or job.charged_seconds <= 0 or job.quota_refunded:
                return
            user = await session.scalar(select(User).where(User.id == job.user_id).with_for_update())
            if user is None:
                raise RuntimeError("Dubbing user not found during quota refund")
            user.free_seconds_left += job.charged_seconds
            job.charged_seconds = 0
            job.quota_refunded = True


async def run_dubbing_pipeline(
    job_id: UUID,
    payload: DubJobCreate | DubJobOptions,
    jobs_store: dict[UUID, DubJobResponse] | None = None,
    voice_preset: dict[str, str] | None = None,
    source_path: Path | None = None,
) -> None:
    if settings.environment == "test" and jobs_store is None:
        return

    media = MediaService()
    preset = voice_preset or {"voice": "Kore", "style": "warm and clear narrator"}
    charged = False
    try:
        await _update_job(job_id, jobs_store, status="processing", progress_pct=5)
        source_url: str | None = None
        if source_path is not None:
            source_type = "upload"
            meta = await media.get_local_video_metadata(source_path)
        else:
            if not isinstance(payload, DubJobCreate):
                raise RuntimeError("YouTube job is missing its source URL")
            source_type = "youtube"
            source_url = str(payload.source_url)
            meta = await media.get_youtube_metadata(source_url)
        ext_id = meta["external_id"]
        duration = meta["duration_sec"]
        await _update_job(job_id, jobs_store, video_duration_sec=duration)

        cache_key = (
            source_type,
            ext_id,
            payload.target_lang,
            payload.voice_persona.value,
            payload.resolution,
        )
        if cache_key in _video_cache:
            _, cached_dur, cached_path = _video_cache[cache_key]
            await _update_job(
                job_id,
                jobs_store,
                video_duration_sec=cached_dur,
                output_video_url=f"/api/v1/dub/jobs/{job_id}/playlist.m3u8",
                output_file_path=cached_path,
                estimated_cost_usd=0.0,
                progress_pct=100,
                status="ready",
            )
            return

        if jobs_store is None:
            await _reserve_quota(job_id, duration)
            charged = True
        await _update_job(job_id, jobs_store, progress_pct=15)
        work_dir = MEDIA_ROOT / str(job_id)
        if source_path is not None:
            video_path = source_path
            audio_path = work_dir / "source.wav"
            await media.extract_audio(str(video_path), str(audio_path))
        else:
            if source_url is None:
                raise RuntimeError("YouTube source URL is missing")
            video_path, audio_path = await media.download_youtube(
                source_url,
                work_dir,
                resolution=payload.resolution,
            )

        await _update_job(job_id, jobs_store, progress_pct=25)
        chunks = await media.split_audio_chunks(
            audio_path, work_dir / "chunks", chunk_sec=settings.chunk_duration_sec
        )
        if not chunks:
            raise RuntimeError("Audio bo'laklarga ajratilmadi")

        dubber = GeminiDubbingService()
        if payload.voice_persona == VoicePersona.narrator:
            try:
                detected_voice = await dubber.detect_vocal_presentation(str(chunks[0]))
            except RuntimeError as exc:
                logger.warning(
                    "Voice auto-detection failed for job %s (%s); keeping the default voice",
                    job_id,
                    type(exc).__name__,
                )
            else:
                if detected_voice in AUTO_VOICE_PRESETS:
                    preset = AUTO_VOICE_PRESETS[detected_voice]
                else:
                    logger.info(
                        "Voice auto-detection was ambiguous for job %s; keeping the default voice",
                        job_id,
                    )
        total = len(chunks)
        completed = 0
        semaphore = asyncio.Semaphore(settings.max_concurrent_chunks)

        async def process_chunk(idx: int, chunk_path: Path) -> tuple[int, Path]:
            nonlocal completed
            if idx > 0:
                await asyncio.sleep(idx * 0.6)
            async with semaphore:
                chunk_dur = await media.get_audio_duration(chunk_path)
                async def dub_with_retry() -> bytes:
                    for attempt in range(4):
                        try:
                            return await dubber.dub_chunk(
                                audio_path=str(chunk_path),
                                voice_id=preset["voice"],
                                style=preset["style"],
                                target_seconds=max(1, int(round(chunk_dur))),
                            )
                        except RuntimeError:
                            if attempt == 3:
                                raise
                            logger.warning(
                                "Dubbing chunk %s failed; retrying attempt %s/3",
                                idx,
                                attempt + 1,
                            )
                            await asyncio.sleep(2**attempt)
                    raise RuntimeError("Dubbing chunk exhausted its retry limit")

                raw_bytes = await dub_with_retry()

                raw_tts_path: Path | None = None
                if raw_bytes:
                    raw_tts_path = work_dir / "tts_raw" / f"raw_{idx:04d}.audio"
                    raw_tts_path.parent.mkdir(parents=True, exist_ok=True)
                    raw_tts_path.write_bytes(raw_bytes)

                aligned_path = work_dir / "tts_aligned" / f"aligned_{idx:04d}.wav"
                await media.align_chunk_duration(raw_tts_path, aligned_path, chunk_dur)

            completed += 1
            await _update_job(job_id, jobs_store, progress_pct=25 + int(60 * completed / total))
            return idx, aligned_path

        tasks = [
            asyncio.create_task(process_chunk(idx, chunk_path))
            for idx, chunk_path in enumerate(chunks)
        ]
        try:
            results = await asyncio.gather(*tasks)
        except Exception:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

        aligned_chunks = [path for _, path in sorted(results, key=lambda item: item[0])]

        final_audio = work_dir / "dubbed_full.wav"
        await media.concat_audio_chunks(aligned_chunks, final_audio)
        await _update_job(job_id, jobs_store, progress_pct=90)

        public_dir = MEDIA_ROOT / "public"
        variant_key = hashlib.sha256("|".join(cache_key).encode()).hexdigest()[:16]
        final_video = public_dir / f"{ext_id}_{variant_key}_uz.mp4"
        await media.mux_dubbed_audio(str(video_path), str(final_audio), str(final_video))
        await media.create_hls_package(final_video, final_video.with_suffix(""))

        output_url = f"/api/v1/dub/jobs/{job_id}/playlist.m3u8"
        _video_cache[cache_key] = (output_url, duration, str(final_video.resolve()))
        if jobs_store is not None:
            await _update_job(
                job_id,
                jobs_store,
                output_video_url=output_url,
                estimated_cost_usd=round((duration / 60.0) * 0.03, 4),
                progress_pct=100,
                status="ready",
            )
        else:
            async with AsyncSessionLocal() as session:
                job = await session.get(DubJob, job_id)
                if job is not None:
                    job.output_video_url = output_url
                    job.output_file_path = str(final_video.resolve())
                    job.estimated_cost_usd = round((duration / 60.0) * 0.03, 4)
                    job.progress_pct = 100
                    job.status = "ready"
                    video = await session.get(Video, job.video_id)
                    if video is not None:
                        video.duration_sec = duration
                        video.status = "ready"
                    await session.commit()

    except Exception as exc:
        if charged:
            await _refund_quota(job_id)
        if isinstance(exc, QuotaExceededError):
            message = str(exc)
        elif isinstance(exc, GeminiConfigurationError):
            message = (
                "Gemini dubbing sozlanmagan. Serverda GEMINI_API_KEY ni sozlab, "
                "job'ni qayta ishga tushirish kerak."
            )
        else:
            logger.error("Dubbing job %s failed (%s)", job_id, type(exc).__name__)
            message = "Dubbing jarayonida xatolik yuz berdi. Keyinroq qayta urinib ko'ring."
        try:
            await _update_job(job_id, jobs_store, status="failed", error_message=message)
        except RuntimeError:
            logger.error("Failed to persist terminal state for job %s", job_id)