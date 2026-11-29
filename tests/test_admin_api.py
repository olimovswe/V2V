from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.security import create_access_token
from app.models.db import AdminAuditLog, DubJob, User, Video


def csrf_headers(client: AsyncClient) -> dict[str, str]:
    token = client.cookies.get("v2v_csrf")
    assert token is not None
    return {"X-CSRF-Token": token}


@pytest.mark.asyncio
async def test_admin_role_gate_quota_adjustment_and_audit(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "operator@example.com", "password": "a-strong-password"},
    )
    assert response.status_code == 201
    user_id = UUID(response.json()["user"]["id"])

    denied = await client.get("/api/v1/admin/overview")
    assert denied.status_code == 403

    async with AsyncSessionLocal() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        assert user is not None
        user.role = "admin"
        await session.commit()

    overview = await client.get("/api/v1/admin/overview")
    assert overview.status_code == 200
    assert overview.json()["users"] == 1

    adjustment = await client.post(
        f"/api/v1/admin/users/{user_id}/quota",
        json={"seconds": 300, "reason": "Sinov uchun quota"},
        headers=csrf_headers(client),
    )
    assert adjustment.status_code == 200
    assert adjustment.json()["free_seconds_left"] == 900

    async with AsyncSessionLocal() as session:
        audit = await session.scalar(select(AdminAuditLog))
        assert audit is not None
        assert audit.action == "user.quota.add"
        assert audit.reason == "Sinov uchun quota"


@pytest.mark.asyncio
async def test_admin_can_retry_only_failed_jobs(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "operator@example.com", "password": "a-strong-password"},
    )
    user_id = UUID(response.json()["user"]["id"])
    async with AsyncSessionLocal() as session:
        user = await session.get(User, user_id)
        assert user is not None
        user.role = "admin"
        await session.commit()

    created = await client.post(
        "/api/v1/dub/jobs",
        json={"source_url": "https://youtube.com/watch?v=abcdefghijk"},
        headers=csrf_headers(client),
    )
    job_id = UUID(created.json()["id"])
    async with AsyncSessionLocal() as session:
        job = await session.get(DubJob, job_id)
        assert job is not None
        job.status = "failed"
        job.error_message = "temporary failure"
        await session.commit()

    retry = await client.post(
        f"/api/v1/admin/jobs/{job_id}/retry",
        headers=csrf_headers(client),
    )
    assert retry.status_code == 200
    assert retry.json()["status"] == "queued"

    conflict = await client.post(
        f"/api/v1/admin/jobs/{job_id}/retry",
        headers=csrf_headers(client),
    )
    assert conflict.status_code == 409


@pytest.mark.asyncio
async def test_admin_retry_fails_fast_when_gemini_key_is_missing(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "operator@example.com", "password": "a-strong-password"},
    )
    user_id = UUID(response.json()["user"]["id"])
    async with AsyncSessionLocal() as session:
        user = await session.get(User, user_id)
        assert user is not None
        user.role = "admin"
        video = Video(
            source_type="youtube",
            external_id="abcdefghijk",
            duration_sec=30,
            status="failed",
        )
        session.add(video)
        await session.flush()
        job = DubJob(
            user_id=user_id,
            video_id=video.id,
            status="failed",
            progress_pct=0,
            target_lang="uz",
            voice_persona="narrator",
            resolution="1080p",
        )
        session.add(job)
        await session.commit()

    monkeypatch.setattr("app.api.dub.settings.gemini_api_key", "")
    response = await client.post(
        f"/api/v1/admin/jobs/{job.id}/retry",
        headers=csrf_headers(client),
    )

    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]


@pytest.mark.asyncio
async def test_admin_cannot_retry_upload_without_a_retained_source(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "operator@example.com", "password": "a-strong-password"},
    )
    user_id = UUID(response.json()["user"]["id"])
    async with AsyncSessionLocal() as session:
        user = await session.get(User, user_id)
        assert user is not None
        user.role = "admin"
        video = Video(source_type="upload", external_id="sha256:source-hash", duration_sec=30, status="failed")
        session.add(video)
        await session.flush()
        job = DubJob(
            user_id=user_id,
            video_id=video.id,
            status="failed",
            progress_pct=0,
            target_lang="uz",
            voice_persona="narrator",
            resolution="1080p",
        )
        session.add(job)
        await session.commit()

    retry = await client.post(
        f"/api/v1/admin/jobs/{job.id}/retry",
        headers=csrf_headers(client),
    )
    assert retry.status_code == 409
    async with AsyncSessionLocal() as session:
        persisted_job = await session.get(DubJob, job.id)
        assert persisted_job is not None
        assert persisted_job.status == "failed"


@pytest.mark.asyncio
async def test_admin_can_search_manage_user_credits_status_and_role(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "operator@example.com", "password": "a-strong-password"},
    )
    admin_id = UUID(response.json()["user"]["id"])
    target_id = UUID("b1d0d821-17d0-41fb-8dcb-6248127e1021")
    async with AsyncSessionLocal() as session:
        admin = await session.get(User, admin_id)
        assert admin is not None
        admin.role = "admin"
        session.add(
            User(
                id=target_id,
                email="video.user@example.com",
                password_hash=None,
                free_seconds_left=600,
            )
        )
        await session.commit()

    headers = csrf_headers(client)
    users = await client.get("/api/v1/admin/users?q=video.user&state=active")
    assert users.status_code == 200
    assert [item["id"] for item in users.json()] == [str(target_id)]

    detail = await client.get(f"/api/v1/admin/users/{target_id}")
    assert detail.status_code == 200
    assert detail.json()["total_jobs"] == 0

    added = await client.post(
        f"/api/v1/admin/users/{target_id}/credits",
        json={"coins": 5, "operation": "add", "reason": "Sinov bonus coin"},
        headers=headers,
    )
    assert added.status_code == 200
    assert added.json()["free_seconds_left"] == 900

    removed = await client.post(
        f"/api/v1/admin/users/{target_id}/credits",
        json={"coins": 2, "operation": "subtract", "reason": "Noto'g'ri bonusni tuzatish"},
        headers=headers,
    )
    assert removed.status_code == 200
    assert removed.json()["free_seconds_left"] == 780

    insufficient = await client.post(
        f"/api/v1/admin/users/{target_id}/credits",
        json={"coins": 14, "operation": "subtract", "reason": "Balansdan ko'p ayirish"},
        headers=headers,
    )
    assert insufficient.status_code == 409
    excessive = await client.post(
        f"/api/v1/admin/users/{target_id}/credits",
        json={"coins": 1666, "operation": "add", "reason": "Quota limitidan oshirish"},
        headers=headers,
    )
    assert excessive.status_code == 409

    promoted = await client.patch(
        f"/api/v1/admin/users/{target_id}/role",
        json={"role": "admin", "reason": "Admin vazifasi uchun"},
        headers=headers,
    )
    assert promoted.status_code == 200
    assert promoted.json()["role"] == "admin"

    demoted = await client.patch(
        f"/api/v1/admin/users/{target_id}/role",
        json={"role": "user", "reason": "Vazifa yakunlandi"},
        headers=headers,
    )
    assert demoted.status_code == 200
    assert demoted.json()["role"] == "user"

    blocked = await client.patch(
        f"/api/v1/admin/users/{target_id}/status",
        json={"is_active": False, "reason": "Hisob tekshiruv uchun vaqtincha bloklandi"},
        headers=headers,
    )
    assert blocked.status_code == 200
    assert blocked.json()["is_active"] is False
    target_session = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {create_access_token(target_id)}"},
    )
    assert target_session.status_code == 401

    audit = await client.get("/api/v1/admin/audit?limit=20")
    assert audit.status_code == 200
    actions = {entry["action"] for entry in audit.json()}
    assert {
        "user.credits.add",
        "user.credits.subtract",
        "user.role.change",
        "user.block",
    }.issubset(actions)

    self_block = await client.patch(
        f"/api/v1/admin/users/{admin_id}/status",
        json={"is_active": False, "reason": "Admin o'zini bloklashga urindi"},
        headers=headers,
    )
    assert self_block.status_code == 409
    self_demote = await client.patch(
        f"/api/v1/admin/users/{admin_id}/role",
        json={"role": "user", "reason": "Admin o'z rolini pasaytirmoqchi"},
        headers=headers,
    )
    assert self_demote.status_code == 409


@pytest.mark.asyncio
async def test_admin_overview_analytics_and_system_status(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "operator@example.com", "password": "a-strong-password"},
    )
    admin_id = UUID(response.json()["user"]["id"])
    async with AsyncSessionLocal() as session:
        admin = await session.get(User, admin_id)
        assert admin is not None
        admin.role = "admin"
        video = Video(source_type="youtube", external_id="abcdefghijk", duration_sec=120, status="ready")
        session.add(video)
        await session.flush()
        session.add(
            DubJob(
                user_id=admin_id,
                video_id=video.id,
                target_lang="uz",
                voice_persona="narrator",
                resolution="1080p",
                status="ready",
                video_duration_sec=120,
                estimated_cost_usd=0.03,
            )
        )
        await session.commit()

    overview = await client.get("/api/v1/admin/overview")
    assert overview.status_code == 200
    assert overview.json()["ready_jobs"] == 1
    assert overview.json()["processed_minutes"] == 2.0
    assert overview.json()["estimated_ai_cost_usd"] == 0.03

    jobs = await client.get("/api/v1/admin/jobs?status=ready&q=abcdefghijk")
    assert jobs.status_code == 200
    assert len(jobs.json()) == 1
    assert jobs.json()[0]["created_at"]

    analytics = await client.get("/api/v1/admin/analytics?days=7")
    assert analytics.status_code == 200
    assert len(analytics.json()["series"]) == 7
    assert sum(day["jobs"] for day in analytics.json()["series"]) == 1

    system = await client.get("/api/v1/admin/system")
    assert system.status_code == 200
    assert system.json()["database"] == "ok"
    assert system.json()["gemini_configured"] is True
    assert isinstance(system.json()["ffprobe_available"], bool)
    assert "in-process" in system.json()["job_execution"]
