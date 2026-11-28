import asyncio
from pathlib import Path
from uuid import UUID

from app.core.config import settings
from app.models.schemas import DubJobCreate, DubJobResponse
from app.services.gemini_dubbing import GeminiDubbingService
from app.services.media import MediaService

MEDIA_ROOT = Path("temp_media")
# Global Video Cache: external_id -> tayyor video URL
_video_cache: dict[str, tuple[str, int]] = {}


async def run_dubbing_pipeline(
    job_id: UUID,
    payload: DubJobCreate,
    jobs_store: dict[UUID, DubJobResponse],
    voice_preset: dict[str, str],
) -> None:
    if settings.environment == "test":
        return

    media = MediaService()
    job = jobs_store[job_id]
    job.status = "processing"
    job.progress_pct = 5

    try:
        meta = await media.get_youtube_metadata(str(payload.source_url))
        ext_id = meta["external_id"]
        duration = meta["duration_sec"]
        job.video_duration_sec = duration

        # 1. Global Kesh tekshiruvi (0 so'm va 0.2 soniyada natija)
        if ext_id in _video_cache:
            cached_url, cached_dur = _video_cache[ext_id]
            job.video_duration_sec = cached_dur
            job.output_video_url = cached_url
            job.estimated_cost_usd = 0.0
            job.progress_pct = 100
            job.status = "ready"
            return

        job.progress_pct = 15
        work_dir = MEDIA_ROOT / str(job_id)
        video_path, audio_path = await media.download_youtube(str(payload.source_url), work_dir)

        job.progress_pct = 25
        chunks = await media.split_audio_chunks(
            audio_path, work_dir / "chunks", chunk_sec=45
        )
        if not chunks:
            raise RuntimeError("Audio bo'laklarga ajratilmadi")

        dubber = GeminiDubbingService()
        total = len(chunks)
        completed = 0
        semaphore = asyncio.Semaphore(settings.max_concurrent_chunks)

        async def process_chunk(idx: int, chunk_path: Path) -> tuple[int, Path]:
            nonlocal completed
            if idx > 0:
                await asyncio.sleep(idx * 0.6)
            async with semaphore:
                chunk_dur = await media.get_audio_duration(chunk_path)
                raw_bytes = await dubber.dub_chunk(
                    audio_path=str(chunk_path),
                    voice_id=voice_preset["voice"],
                    style=voice_preset["style"],
                    target_seconds=max(1, int(round(chunk_dur))),
                )

                raw_tts_path: Path | None = None
                if raw_bytes:
                    raw_tts_path = work_dir / "tts_raw" / f"raw_{idx:04d}.audio"
                    raw_tts_path.parent.mkdir(parents=True, exist_ok=True)
                    raw_tts_path.write_bytes(raw_bytes)

                aligned_path = work_dir / "tts_aligned" / f"aligned_{idx:04d}.wav"
                await media.align_chunk_duration(raw_tts_path, aligned_path, chunk_dur)

            completed += 1
            job.progress_pct = 25 + int(60 * completed / total)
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
        job.progress_pct = 90

        public_dir = MEDIA_ROOT / "public"
        final_video = public_dir / f"{ext_id}_uz.mp4"
        await media.mux_dubbed_audio(str(video_path), str(final_audio), str(final_video))

        public_url = f"/media/public/{ext_id}_uz.mp4"
        _video_cache[ext_id] = (public_url, duration)

        job.output_video_url = public_url
        job.estimated_cost_usd = round((duration / 60.0) * 0.03, 4)
        job.progress_pct = 100
        job.status = "ready"

    except Exception as exc:
        import traceback
        traceback.print_exc()
        job.status = "failed"
        job.error_message = f"{type(exc).__name__}: {exc}"[:400]