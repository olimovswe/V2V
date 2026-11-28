import pytest
from httpx import ASGITransport, AsyncClient
from app.main import app
from app.models.db import Base


@pytest.mark.asyncio
async def test_health_endpoint() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_db_schema_constraints_exist() -> None:
    tables = Base.metadata.tables
    assert {"users", "videos", "dub_jobs", "video_chunks"}.issubset(tables.keys())
    video_constraints = {c.name for c in tables["videos"].constraints}
    assert "uq_videos_source_external" in video_constraints