from pathlib import Path
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api import dub
from app.core.database import AsyncSessionLocal
from app.models.db import DubJob, Video


async def register_user(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "upload@example.com", "password": "a-strong-password"},
    )
    assert response.status_code == 201


@pytest.mark.asyncio
async def test_upload_creates_owned_job_and_hash_named_mp4(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    await register_user(client)
    monkeypatch.setattr(dub, "UPLOAD_ROOT", tmp_path)

    async def fake_metadata(_self, video_path: Path) -> dict:
        return {
            "external_id": video_path.stem,
            "title": "local test video",
            "duration_sec": 30,
        }

    monkeypatch.setattr(dub.MediaService, "get_local_video_metadata", fake_metadata)
    response = await client.post(
        "/api/v1/dub/uploads?voice_persona=male&resolution=720p",
        content=b"\x00\x00\x00\x18ftypisomtest-data",
        headers={
            "Content-Type": "video/mp4",
            "X-CSRF-Token": client.cookies.get("v2v_csrf", ""),
        },
    )

    assert response.status_code == 202
    job_id = response.json()["id"]
    stored_files = list(tmp_path.glob("*.mp4"))
    assert len(stored_files) == 1
    assert stored_files[0].read_bytes() == b"\x00\x00\x00\x18ftypisomtest-data"

    async with AsyncSessionLocal() as session:
        job = await session.get(DubJob, UUID(job_id))
        assert job is not None
        assert job.voice_persona == "male"
        assert job.resolution == "720p"
        video = await session.scalar(select(Video).where(Video.id == job.video_id))
        assert video is not None
        assert video.source_type == "upload"
        assert video.duration_sec == 30


@pytest.mark.asyncio
async def test_upload_rejects_non_mp4_and_oversized_body(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    await register_user(client)
    monkeypatch.setattr(dub, "UPLOAD_ROOT", tmp_path)
    headers = {
        "Content-Type": "video/mp4",
        "X-CSRF-Token": client.cookies.get("v2v_csrf", ""),
    }

    invalid = await client.post(
        "/api/v1/dub/uploads",
        content=b"not an mp4 file at all",
        headers=headers,
    )
    assert invalid.status_code == 415

    monkeypatch.setattr(dub.settings, "max_upload_size_bytes", 16)
    oversized = await client.post(
        "/api/v1/dub/uploads",
        content=b"\x00\x00\x00\x18ftypisom-this-is-too-long",
        headers=headers,
    )
    assert oversized.status_code == 413
    assert list(tmp_path.iterdir()) == []
