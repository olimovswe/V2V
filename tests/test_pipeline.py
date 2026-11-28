import asyncio
from pathlib import Path
from uuid import uuid4

import pytest

from app.models.schemas import DubJobCreate, DubJobResponse
from app.services import pipeline


@pytest.mark.asyncio
async def test_pipeline_runs_45s_chunks_in_parallel_and_preserves_order(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(pipeline.settings, "environment", "development")
    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    pipeline._video_cache.clear()

    split_chunk_sec: list[int] = []
    concat_order: list[str] = []
    progress_snapshots: list[int] = []

    class FakeMediaService:
        async def get_youtube_metadata(self, _url: str) -> dict:
            return {"external_id": "vid_parallel", "title": "Test", "duration_sec": 135}

        async def download_youtube(self, _url: str, work_dir: Path) -> tuple[Path, Path]:
            work_dir.mkdir(parents=True, exist_ok=True)
            v = work_dir / "source.mp4"
            a = work_dir / "source.wav"
            v.write_bytes(b"mp4")
            a.write_bytes(b"wav")
            return v, a

        async def split_audio_chunks(self, _audio: Path, chunks_dir: Path, chunk_sec: int = 45) -> list[Path]:
            split_chunk_sec.append(chunk_sec)
            chunks_dir.mkdir(parents=True, exist_ok=True)
            paths = []
            for i in range(3):
                p = chunks_dir / f"chunk_{i:04d}.wav"
                p.write_bytes(b"wav")
                paths.append(p)
            return paths

        async def get_audio_duration(self, _path: Path) -> float:
            return 45.0

        async def align_chunk_duration(self, _raw: Path | None, aligned_path: Path, _dur: float) -> None:
            aligned_path.parent.mkdir(parents=True, exist_ok=True)
            aligned_path.write_bytes(b"aligned")

        async def concat_audio_chunks(self, chunk_paths: list[Path], output_path: Path) -> None:
            concat_order.extend(p.name for p in chunk_paths)
            output_path.write_bytes(b"full_wav")

        async def mux_dubbed_audio(self, _v: str, _a: str, output_path: str) -> None:
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            Path(output_path).write_bytes(b"final_mp4")

    class FakeDubber:
        async def dub_chunk(self, audio_path: str, **_kwargs) -> bytes:
            # Chunk 0 finishes last to prove ordering comes from index, not completion time
            if "chunk_0000" in audio_path:
                await asyncio.sleep(0.06)
            elif "chunk_0001" in audio_path:
                await asyncio.sleep(0.01)
            else:
                await asyncio.sleep(0.03)
            return b"RIFFtts"

    monkeypatch.setattr(pipeline, "MediaService", FakeMediaService)
    monkeypatch.setattr(pipeline, "GeminiDubbingService", FakeDubber)

    job_id = uuid4()
    job = DubJobResponse(id=job_id, status="queued", progress_pct=0)
    orig_setattr = DubJobResponse.__setattr__

    def track_progress(self, name, value):
        orig_setattr(self, name, value)
        if name == "progress_pct":
            progress_snapshots.append(value)

    monkeypatch.setattr(DubJobResponse, "__setattr__", track_progress)

    jobs_store = {job_id: job}
    payload = DubJobCreate(source_url="https://youtube.com/watch?v=vid_parallel")
    await pipeline.run_dubbing_pipeline(job_id, payload, jobs_store, {"voice": "Kore", "style": "warm"})

    assert split_chunk_sec == [45]
    assert concat_order == ["aligned_0000.wav", "aligned_0001.wav", "aligned_0002.wav"]
    assert job.status == "ready"
    assert job.progress_pct == 100
    assert [45, 65, 85] == [p for p in progress_snapshots if p in (45, 65, 85)]


@pytest.mark.asyncio
async def test_pipeline_cancels_remaining_tasks_on_chunk_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(pipeline.settings, "environment", "development")
    monkeypatch.setattr(pipeline.settings, "max_concurrent_chunks", 3)
    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    pipeline._video_cache.clear()

    cancelled_chunks: list[str] = []

    class FakeMediaService:
        async def get_youtube_metadata(self, _url: str) -> dict:
            return {"external_id": "vid_fail", "title": "Fail", "duration_sec": 90}

        async def download_youtube(self, _url: str, work_dir: Path) -> tuple[Path, Path]:
            work_dir.mkdir(parents=True, exist_ok=True)
            v = work_dir / "source.mp4"
            a = work_dir / "source.wav"
            v.write_bytes(b"mp4")
            a.write_bytes(b"wav")
            return v, a

        async def split_audio_chunks(self, _audio: Path, chunks_dir: Path, chunk_sec: int = 45) -> list[Path]:
            chunks_dir.mkdir(parents=True, exist_ok=True)
            paths = []
            for i in range(3):
                p = chunks_dir / f"chunk_{i:04d}.wav"
                p.write_bytes(b"wav")
                paths.append(p)
            return paths

        async def get_audio_duration(self, _path: Path) -> float:
            return 45.0

    class FakeDubber:
        async def dub_chunk(self, audio_path: str, **_kwargs) -> bytes:
            if "chunk_0001" in audio_path:
                await asyncio.sleep(0.8)
                raise RuntimeError("chunk 1 boom")
            try:
                await asyncio.sleep(5.0)
            except asyncio.CancelledError:
                cancelled_chunks.append(Path(audio_path).name)
                raise
            return b""

    monkeypatch.setattr(pipeline, "MediaService", FakeMediaService)
    monkeypatch.setattr(pipeline, "GeminiDubbingService", FakeDubber)

    job_id = uuid4()
    job = DubJobResponse(id=job_id, status="queued", progress_pct=0)
    jobs_store = {job_id: job}
    payload = DubJobCreate(source_url="https://youtube.com/watch?v=vid_fail")

    await pipeline.run_dubbing_pipeline(job_id, payload, jobs_store, {"voice": "Kore", "style": "warm"})

    assert job.status == "failed"
    assert "chunk 1 boom" in (job.error_message or "")
    assert set(cancelled_chunks) == {"chunk_0000.wav", "chunk_0002.wav"}
