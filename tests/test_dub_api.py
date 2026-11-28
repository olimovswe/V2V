from httpx import ASGITransport, AsyncClient
import pytest

from app.main import app
from app.api.dub import _jobs


@pytest.mark.asyncio
async def test_create_dub_job_returns_accepted() -> None:
    _jobs.clear()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/dub/jobs",
            json={
                "source_url": "https://youtube.com/watch?v=abc",
                "target_lang": "uz",
                "voice_persona": "female",
                "resolution": "1080p",
            },
        )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert body["progress_pct"] == 0
    assert body["id"] in {str(job_id) for job_id in _jobs}


@pytest.mark.asyncio
async def test_create_dub_job_rejects_invalid_source_url() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/dub/jobs",
            json={"source_url": "not-a-url"},
        )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_list_voice_presets_has_adult_and_child_options() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/dub/voices")

    assert response.status_code == 200
    voices = response.json()
    assert {"male", "female", "child", "narrator"} <= voices.keys()
