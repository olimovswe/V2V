from pathlib import Path
import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.security import get_current_user
from app.models.db import DubJob, User

router = APIRouter(prefix="/api/v1", tags=["media"])
_HLS_SEGMENT_RE = re.compile(r"segment_\d{5}\.ts")


async def _get_owned_output_dir(
    job_id: UUID,
    user: User,
    session: AsyncSession,
) -> Path:
    job = await session.scalar(select(DubJob).where(DubJob.id == job_id))
    if job is None or (job.user_id != user.id and user.role != "admin"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dub job not found")
    if job.status != "ready" or not job.output_file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video hali tayyor emas")
    return Path(job.output_file_path).with_suffix("")


@router.get("/dub/jobs/{job_id}/media")
async def get_job_media(
    job_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    job = await session.scalar(select(DubJob).where(DubJob.id == job_id))
    if job is None or (job.user_id != user.id and user.role != "admin"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dub job not found")
    if job.status != "ready" or not job.output_file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video hali tayyor emas")

    path = Path(job.output_file_path)
    if not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Natija fayli topilmadi")
    return FileResponse(path, media_type="video/mp4", filename=f"v2v-{job.id}.mp4")


@router.get("/dub/jobs/{job_id}/playlist.m3u8")
async def get_job_playlist(
    job_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    output_dir = await _get_owned_output_dir(job_id, user, session)
    playlist = output_dir / "playlist.m3u8"
    if not playlist.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="HLS playlist topilmadi")
    return FileResponse(
        playlist,
        media_type="application/vnd.apple.mpegurl",
        headers={"Cache-Control": "private, max-age=60"},
    )


@router.get("/dub/jobs/{job_id}/{segment_name}")
async def get_job_hls_segment(
    job_id: UUID,
    segment_name: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    if not _HLS_SEGMENT_RE.fullmatch(segment_name):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="HLS segment topilmadi")
    output_dir = await _get_owned_output_dir(job_id, user, session)
    segment = output_dir / segment_name
    if not segment.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="HLS segment topilmadi")
    return FileResponse(
        segment,
        media_type="video/mp2t",
        headers={"Cache-Control": "private, max-age=3600"},
    )
