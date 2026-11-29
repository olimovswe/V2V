from pathlib import Path
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.db import DubJob


async def register_user(client: AsyncClient, email: str) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a-strong-password"},
    )
    assert response.status_code == 201


@pytest.mark.asyncio
async def test_create_and_list_jobs_are_owner_scoped(client: AsyncClient) -> None:
    await register_user(client, "first@example.com")
    csrf_token = client.cookies.get("v2v_csrf")
    payload = {"source_url": "https://www.youtube.com/watch?v=abcdefghijk"}

    missing_csrf = await client.post("/api/v1/dub/jobs", json=payload)
    assert missing_csrf.status_code == 403

    created = await client.post(
        "/api/v1/dub/jobs",
        json=payload,
        headers={"X-CSRF-Token": csrf_token or ""},
    )
    assert created.status_code == 202
    job_id = created.json()["id"]
    assert created.json()["status"] == "queued"

    own_jobs = await client.get("/api/v1/dub/jobs")
    assert len(own_jobs.json()) == 1
    assert own_jobs.json()[0]["id"] == job_id

    await client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": client.cookies.get("v2v_csrf", "")},
    )
    await register_user(client, "second@example.com")
    other_user_job = await client.get(f"/api/v1/dub/jobs/{job_id}")
    assert other_user_job.status_code == 404


@pytest.mark.asyncio
async def test_job_creation_rejects_non_youtube_and_invalid_ids(client: AsyncClient) -> None:
    await register_user(client, "person@example.com")
    headers = {"X-CSRF-Token": client.cookies.get("v2v_csrf", "")}
    for source_url in (
        "https://example.com/watch?v=abcdefghijk",
        "https://youtube.com/watch?v=short",
        "https://youtube.com:444/watch?v=abcdefghijk",
        "https://user@youtube.com/watch?v=abcdefghijk",
    ):
        response = await client.post(
            "/api/v1/dub/jobs",
            json={"source_url": source_url},
            headers=headers,
        )
        assert response.status_code == 422


@pytest.mark.asyncio
async def test_job_creation_fails_fast_when_gemini_key_is_missing(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_user(client, "missing-key@example.com")
    monkeypatch.setattr("app.api.dub.settings.gemini_api_key", "")
    response = await client.post(
        "/api/v1/dub/jobs",
        json={"source_url": "https://youtube.com/watch?v=abcdefghijk"},
        headers={"X-CSRF-Token": client.cookies.get("v2v_csrf", "")},
    )

    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]
    jobs = await client.get("/api/v1/dub/jobs")
    assert jobs.json() == []


@pytest.mark.asyncio
async def test_media_download_is_owner_scoped(client: AsyncClient, tmp_path: Path) -> None:
    await register_user(client, "owner@example.com")
    created = await client.post(
        "/api/v1/dub/jobs",
        json={"source_url": "https://youtube.com/watch?v=abcdefghijk"},
        headers={"X-CSRF-Token": client.cookies.get("v2v_csrf", "")},
    )
    assert created.status_code == 202
    job_id = UUID(created.json()["id"])
    output = tmp_path / "output.mp4"
    output.write_bytes(b"mp4 content")
    hls_dir = output.with_suffix("")
    hls_dir.mkdir()
    (hls_dir / "playlist.m3u8").write_text(
        "#EXTM3U\nsegment_00000.ts\n",
        encoding="utf-8",
    )
    (hls_dir / "segment_00000.ts").write_bytes(b"segment")

    async with AsyncSessionLocal() as session:
        job = await session.scalar(select(DubJob).where(DubJob.id == job_id))
        assert job is not None
        job.status = "ready"
        job.output_file_path = str(output)
        await session.commit()

    owner_response = await client.get(f"/api/v1/dub/jobs/{job_id}/media")
    assert owner_response.status_code == 200
    assert owner_response.content == b"mp4 content"
    playlist_response = await client.get(f"/api/v1/dub/jobs/{job_id}/playlist.m3u8")
    assert playlist_response.status_code == 200
    assert playlist_response.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    segment_response = await client.get(f"/api/v1/dub/jobs/{job_id}/segment_00000.ts")
    assert segment_response.status_code == 200
    assert segment_response.content == b"segment"
    traversal_response = await client.get(f"/api/v1/dub/jobs/{job_id}/../output.mp4")
    assert traversal_response.status_code in (404, 422)

    await client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": client.cookies.get("v2v_csrf", "")},
    )
    await register_user(client, "other@example.com")
    other_response = await client.get(f"/api/v1/dub/jobs/{job_id}/media")
    assert other_response.status_code == 404
    other_playlist_response = await client.get(f"/api/v1/dub/jobs/{job_id}/playlist.m3u8")
    assert other_playlist_response.status_code == 404
