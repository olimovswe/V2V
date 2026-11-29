from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.db import DubJob, User, Video
from app.services.pipeline import QuotaExceededError, _refund_quota, _reserve_quota


@pytest.mark.asyncio
async def test_quota_reservation_and_refund_are_safe_to_retry() -> None:
    user_id = uuid4()
    video_id = uuid4()
    job_id = uuid4()
    async with AsyncSessionLocal() as session:
        session.add(User(id=user_id, email="quota@example.com", password_hash="unused", free_seconds_left=60))
        session.add(Video(id=video_id, source_type="youtube", external_id="abcdefghijk", duration_sec=60))
        session.add(DubJob(id=job_id, user_id=user_id, video_id=video_id))
        await session.commit()

    await _reserve_quota(job_id, 30)
    with pytest.raises(QuotaExceededError):
        await _reserve_quota(job_id, 61)

    async with AsyncSessionLocal() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        job = await session.get(DubJob, job_id)
        assert user is not None and user.free_seconds_left == 30
        assert job is not None and job.charged_seconds == 30

    await _refund_quota(job_id)
    await _refund_quota(job_id)
    async with AsyncSessionLocal() as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        job = await session.get(DubJob, job_id)
        assert user is not None and user.free_seconds_left == 60
        assert job is not None and job.charged_seconds == 0 and job.quota_refunded
