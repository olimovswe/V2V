from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy import String, case, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_session
from app.core.security import require_admin, require_csrf
from app.models.db import AdminAuditLog, DubJob, User, Video
from app.models.schemas import (
    AdminUserDetailResponse,
    AdminUserRoleRequest,
    AdminJobResponse,
    AdminUserResponse,
    AdminUserStatusRequest,
    CreditAdjustmentRequest,
    DubJobCreate,
    QuotaAdjustmentRequest,
)
from app.services.pipeline import run_dubbing_pipeline
from app.api.dub import VOICE_PRESETS, require_gemini_api_key
from app.services.ffmpeg_locator import find_media_binary

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
SECONDS_PER_COIN = 60
MAX_QUOTA_SECONDS = 100_000


def _user_response(user: User) -> AdminUserResponse:
    return AdminUserResponse(
        id=user.id,
        email=user.email,
        telegram_username=user.telegram_username,
        role=user.role,
        free_seconds_left=user.free_seconds_left,
        created_at=user.created_at,
        is_active=user.is_active,
    )


def _search_pattern(query: str) -> str:
    escaped = query.strip().replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _job_status(value: str) -> Literal["queued", "processing", "ready", "failed"]:
    if value == "queued":
        return "queued"
    if value == "processing":
        return "processing"
    if value == "ready":
        return "ready"
    if value == "failed":
        return "failed"
    raise ValueError(f"Unsupported persisted job status: {value}")


@router.get("/overview")
async def overview(
    _: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, int | float]:
    user_stats = (
        await session.execute(
            select(
                func.count(User.id),
                func.sum(case((User.is_active.is_(True), 1), else_=0)),
            )
        )
    ).one()
    users, active_users = user_stats
    job_stats = (
        await session.execute(
            select(
                func.count(DubJob.id),
                func.sum(case((DubJob.status == "queued", 1), else_=0)),
                func.sum(case((DubJob.status == "processing", 1), else_=0)),
                func.sum(case((DubJob.status == "ready", 1), else_=0)),
                func.sum(case((DubJob.status == "failed", 1), else_=0)),
                func.coalesce(func.sum(DubJob.estimated_cost_usd), 0.0),
                func.count(func.distinct(DubJob.user_id)),
                func.count(
                    func.distinct(case((DubJob.status == "ready", DubJob.user_id), else_=None))
                ),
            )
        )
    ).one()
    jobs, queued, processing, ready, failed, estimated_cost, users_with_jobs, users_with_ready_jobs = job_stats
    users = users or 0
    active_users = active_users or 0
    jobs = jobs or 0
    queued = queued or 0
    processing = processing or 0
    ready = ready or 0
    failed = failed or 0
    estimated_cost = float(estimated_cost or 0.0)
    processed_seconds = await session.scalar(
        select(
            func.coalesce(
                func.sum(func.coalesce(DubJob.video_duration_sec, Video.duration_sec)),
                0,
            )
        )
        .select_from(DubJob)
        .join(Video, Video.id == DubJob.video_id)
        .where(DubJob.status == "ready")
    ) or 0
    users_with_jobs = users_with_jobs or 0
    users_with_ready_jobs = users_with_ready_jobs or 0
    return {
        "users": users,
        "active_users": active_users,
        "blocked_users": users - active_users,
        "jobs": jobs,
        "queued_jobs": queued,
        "processing_jobs": processing,
        "ready_jobs": ready,
        "failed_jobs": failed,
        "estimated_ai_cost_usd": round(float(estimated_cost), 4),
        "processed_minutes": round(processed_seconds / 60, 1),
        "users_with_jobs": users_with_jobs,
        "users_with_ready_jobs": users_with_ready_jobs,
    }


@router.get("/analytics")
async def analytics(
    days: int = Query(default=7, ge=7, le=90),
    _: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    today = datetime.now(timezone.utc).date()
    first_day = today - timedelta(days=days - 1)
    start = datetime.combine(first_day, datetime.min.time(), tzinfo=timezone.utc)
    end = datetime.combine(today + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    user_rows = (
        await session.execute(
            select(func.date(User.created_at), func.count())
            .where(User.created_at >= start, User.created_at < end)
            .group_by(func.date(User.created_at))
        )
    ).all()
    job_rows = (
        await session.execute(
            select(func.date(DubJob.created_at), DubJob.status, func.count())
            .where(DubJob.created_at >= start, DubJob.created_at < end)
            .group_by(func.date(DubJob.created_at), DubJob.status)
        )
    ).all()
    users_by_day = {str(day): count for day, count in user_rows}
    jobs_by_day: dict[str, dict[str, int]] = {}
    for day, job_status, count in job_rows:
        jobs_by_day.setdefault(str(day), {})[job_status] = count
    series = []
    for day_offset in range(days):
        day = first_day + timedelta(days=day_offset)
        day_key = day.isoformat()
        counts = jobs_by_day.get(day_key, {})
        series.append({
            "date": day_key,
            "users": users_by_day.get(day_key, 0),
            "jobs": sum(counts.values()),
            "ready_jobs": counts.get("ready", 0),
            "failed_jobs": counts.get("failed", 0),
        })
    return {"days": days, "series": series}


@router.get("/system")
async def system_status(
    _: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str | bool]:
    try:
        await session.scalar(select(1))
        database_status = "ok"
    except SQLAlchemyError:
        database_status = "error"
    try:
        find_media_binary("ffmpeg")
        ffmpeg_available = True
    except FileNotFoundError:
        ffmpeg_available = False
    try:
        find_media_binary("ffprobe")
        ffprobe_available = True
    except FileNotFoundError:
        ffprobe_available = False
    return {
        "database": database_status,
        "ffmpeg_available": ffmpeg_available,
        "ffprobe_available": ffprobe_available,
        "gemini_configured": bool(settings.gemini_api_key.strip()),
        "job_execution": "FastAPI BackgroundTasks (in-process)",
    }


@router.get("/jobs", response_model=list[AdminJobResponse])
async def list_jobs(
    status_filter: str | None = Query(default=None, alias="status", pattern="^(queued|processing|ready|failed)$"),
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> list[AdminJobResponse]:
    statement = (
        select(DubJob, User.email, User.telegram_username, Video.external_id)
        .join(User, User.id == DubJob.user_id)
        .join(Video, Video.id == DubJob.video_id)
        .order_by(DubJob.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if status_filter:
        statement = statement.where(DubJob.status == status_filter)
    if q and q.strip():
        pattern = _search_pattern(q)
        statement = statement.where(
            or_(
                User.email.ilike(pattern, escape="\\"),
                User.telegram_username.ilike(pattern, escape="\\"),
                Video.external_id.ilike(pattern, escape="\\"),
            )
        )
    rows = (await session.execute(statement)).all()
    return [
        AdminJobResponse(
            id=job.id,
            status=_job_status(job.status),
            progress_pct=job.progress_pct,
            video_duration_sec=job.video_duration_sec,
            output_video_url=job.output_video_url,
            estimated_cost_usd=job.estimated_cost_usd,
            error_message=job.error_message,
            created_at=job.created_at,
            owner_email=email or (f"@{telegram_username}" if telegram_username else "Telegram hisob"),
            source_video_id=external_id,
        )
        for job, email, telegram_username, external_id in rows
    ]


@router.get("/users", response_model=list[AdminUserResponse])
async def list_users(
    q: str | None = Query(default=None, max_length=100),
    role_filter: str | None = Query(default=None, alias="role", pattern="^(user|admin)$"),
    state: str | None = Query(default=None, pattern="^(active|blocked)$"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> list[AdminUserResponse]:
    statement = select(User).order_by(User.created_at.desc())
    if q and q.strip():
        pattern = _search_pattern(q)
        statement = statement.where(
            or_(
                User.email.ilike(pattern, escape="\\"),
                User.telegram_username.ilike(pattern, escape="\\"),
                User.telegram_user_id.ilike(pattern, escape="\\"),
                User.id.cast(String).ilike(pattern, escape="\\"),
            )
        )
    if role_filter:
        statement = statement.where(User.role == role_filter)
    if state:
        statement = statement.where(User.is_active.is_(state == "active"))
    users = (await session.scalars(statement.limit(limit).offset(offset))).all()
    return [_user_response(user) for user in users]


@router.get("/users/{user_id}", response_model=AdminUserDetailResponse)
async def get_user_detail(
    user_id: UUID,
    _: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminUserDetailResponse:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User topilmadi")
    job_counts = (
        await session.execute(
            select(DubJob.status, func.count())
            .where(DubJob.user_id == user_id)
            .group_by(DubJob.status)
        )
    ).all()
    counts = {job_status: count for job_status, count in job_counts}
    return AdminUserDetailResponse(
        **_user_response(user).model_dump(),
        total_jobs=sum(counts.values()),
        ready_jobs=counts.get("ready", 0),
        failed_jobs=counts.get("failed", 0),
    )


@router.post("/users/{user_id}/quota", response_model=AdminUserResponse)
async def add_quota(
    user_id: UUID,
    payload: QuotaAdjustmentRequest,
    _: None = Depends(require_csrf),
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminUserResponse:
    user = await session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User topilmadi")
    user.free_seconds_left += payload.seconds
    session.add(
        AdminAuditLog(
            actor_user_id=admin.id,
            action="user.quota.add",
            resource_type="user",
            resource_id=str(user.id),
            reason=payload.reason,
            details={"seconds_added": payload.seconds},
        )
    )
    await session.commit()
    await session.refresh(user)
    return _user_response(user)


@router.post("/users/{user_id}/credits", response_model=AdminUserResponse)
async def adjust_user_credits(
    user_id: UUID,
    payload: CreditAdjustmentRequest,
    _: None = Depends(require_csrf),
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminUserResponse:
    user = await session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User topilmadi")
    delta = payload.coins * SECONDS_PER_COIN
    new_balance = user.free_seconds_left + delta if payload.operation == "add" else user.free_seconds_left - delta
    if new_balance < 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Coin balansi yetarli emas")
    if new_balance > MAX_QUOTA_SECONDS:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quota limiti 100 000 sekund")
    user.free_seconds_left = new_balance
    session.add(
        AdminAuditLog(
            actor_user_id=admin.id,
            action=f"user.credits.{payload.operation}",
            resource_type="user",
            resource_id=str(user.id),
            reason=payload.reason,
            details={
                "coins": payload.coins,
                "seconds": delta,
                "operation": payload.operation,
                "balance_seconds": new_balance,
            },
        )
    )
    await session.commit()
    await session.refresh(user)
    return _user_response(user)


@router.patch("/users/{user_id}/status", response_model=AdminUserResponse)
async def set_user_status(
    user_id: UUID,
    payload: AdminUserStatusRequest,
    _: None = Depends(require_csrf),
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminUserResponse:
    user = await session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User topilmadi")
    if user.id == admin.id and not payload.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Admin o'z akkauntini bloklay olmaydi")
    if user.is_active == payload.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Akkaunt allaqachon shu holatda")
    if user.role == "admin" and user.is_active and not payload.is_active:
        active_admins = await session.scalar(
            select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))
        ) or 0
        if active_admins <= 1:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Oxirgi faol adminni bloklab bo'lmaydi")
    user.is_active = payload.is_active
    session.add(
        AdminAuditLog(
            actor_user_id=admin.id,
            action="user.activate" if payload.is_active else "user.block",
            resource_type="user",
            resource_id=str(user.id),
            reason=payload.reason,
            details={"is_active": user.is_active},
        )
    )
    await session.commit()
    await session.refresh(user)
    return _user_response(user)


@router.patch("/users/{user_id}/role", response_model=AdminUserResponse)
async def set_user_role(
    user_id: UUID,
    payload: AdminUserRoleRequest,
    _: None = Depends(require_csrf),
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminUserResponse:
    user = await session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User topilmadi")
    if user.id == admin.id and payload.role != "admin":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Admin o'z rolini pasaytira olmaydi")
    bootstrap_email = (settings.bootstrap_admin_email or "").strip().lower()
    if payload.role == "user" and user.email and user.email.lower() == bootstrap_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Bootstrap admin rolini env konfiguratsiyasi mavjudligida pasaytirib bo'lmaydi",
        )
    if user.role == payload.role:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Foydalanuvchi shu rolda")
    if user.role == "admin" and user.is_active and payload.role == "user":
        active_admins = await session.scalar(
            select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))
        ) or 0
        if active_admins <= 1:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Oxirgi faol admin rolini o'zgartirib bo'lmaydi")
    previous_role = user.role
    user.role = payload.role
    session.add(
        AdminAuditLog(
            actor_user_id=admin.id,
            action="user.role.change",
            resource_type="user",
            resource_id=str(user.id),
            reason=payload.reason,
            details={"from": previous_role, "to": user.role},
        )
    )
    await session.commit()
    await session.refresh(user)
    return _user_response(user)


@router.post(
    "/jobs/{job_id}/retry",
    response_model=AdminJobResponse,
    dependencies=[Depends(require_csrf), Depends(require_gemini_api_key)],
)
async def retry_failed_job(
    job_id: UUID,
    background_tasks: BackgroundTasks,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminJobResponse:
    job = await session.scalar(select(DubJob).where(DubJob.id == job_id).with_for_update())
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dub job not found")
    if job.status != "failed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Faqat muvaffaqiyatsiz job qayta ishga tushadi")
    video = await session.get(Video, job.video_id)
    owner = await session.get(User, job.user_id)
    if video is None or owner is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Job ma'lumotlari to'liq emas")
    if video.source_type != "youtube":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="MP4 upload manbasi saqlanmagan; bu job'ni qayta ishga tushirib bo'lmaydi",
        )
    try:
        payload = DubJobCreate.model_validate({
            "source_url": f"https://www.youtube.com/watch?v={video.external_id}",
            "target_lang": job.target_lang,
            "voice_persona": job.voice_persona,
            "resolution": job.resolution,
        })
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Job konfiguratsiyasi yaroqsiz; retry qilinmadi",
        ) from exc

    job.status = "queued"
    job.progress_pct = 0
    job.error_message = None
    job.output_video_url = None
    job.output_file_path = None
    job.video_duration_sec = None
    job.estimated_cost_usd = None
    session.add(
        AdminAuditLog(
            actor_user_id=admin.id,
            action="job.retry",
            resource_type="dub_job",
            resource_id=str(job.id),
            reason="Admin tomonidan qayta ishga tushirildi",
            details={"owner_user_id": str(owner.id)},
        )
    )
    await session.commit()

    background_tasks.add_task(
        run_dubbing_pipeline,
        job.id,
        payload,
        voice_preset=VOICE_PRESETS[payload.voice_persona],
    )
    return AdminJobResponse(
        id=job.id,
        status=_job_status(job.status),
        progress_pct=job.progress_pct,
        video_duration_sec=job.video_duration_sec,
        output_video_url=job.output_video_url,
        estimated_cost_usd=job.estimated_cost_usd,
        error_message=job.error_message,
        created_at=job.created_at,
        owner_email=owner.email or (
            f"@{owner.telegram_username}" if owner.telegram_username else "Telegram hisob"
        ),
        source_video_id=video.external_id,
    )


@router.get("/audit")
async def list_audit_log(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, object]]:
    entries = (
        await session.scalars(
            select(AdminAuditLog).order_by(AdminAuditLog.created_at.desc()).limit(limit).offset(offset)
        )
    ).all()
    return [
        {
            "id": entry.id,
            "actor_user_id": entry.actor_user_id,
            "action": entry.action,
            "resource_type": entry.resource_type,
            "resource_id": entry.resource_id,
            "reason": entry.reason,
            "details": entry.details,
            "created_at": entry.created_at,
        }
        for entry in entries
    ]
