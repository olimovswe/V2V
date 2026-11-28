import asyncio
import json
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from fastapi.responses import StreamingResponse

from app.models.schemas import DubJobCreate, DubJobResponse, VoicePersona
from app.services.pipeline import run_dubbing_pipeline

router = APIRouter(prefix="/api/v1", tags=["dubbing"])

_jobs: dict[UUID, DubJobResponse] = {}

VOICE_PRESETS: dict[VoicePersona, dict[str, str]] = {
    VoicePersona.narrator: {"voice": "Kore", "style": "warm and clear narrator"},
    VoicePersona.male: {"voice": "Puck", "style": "natural Uzbek adult male"},
    VoicePersona.female: {"voice": "Kore", "style": "natural Uzbek adult female"},
    VoicePersona.child: {"voice": "Leda", "style": "bright and natural Uzbek child"},
    VoicePersona.male_deep: {"voice": "Charon", "style": "deep and confident Uzbek adult male"},
    VoicePersona.female_warm: {"voice": "Zephyr", "style": "warm and expressive Uzbek adult female"},
}


@router.post("/dub/jobs", response_model=DubJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_dub_job(
    payload: DubJobCreate,
    background_tasks: BackgroundTasks,
) -> DubJobResponse:
    job_id = uuid4()
    job = DubJobResponse(
        id=job_id,
        status="queued",
        progress_pct=0,
    )
    _jobs[job_id] = job
    preset = VOICE_PRESETS[payload.voice_persona]
    background_tasks.add_task(run_dubbing_pipeline, job_id, payload, _jobs, preset)
    return job


@router.get("/dub/jobs/{job_id}", response_model=DubJobResponse)
async def get_dub_job(job_id: UUID) -> DubJobResponse:
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dub job not found")
    return job


@router.get("/dub/jobs/{job_id}/stream")
async def stream_dub_job(job_id: UUID) -> StreamingResponse:
    if job_id not in _jobs:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dub job not found")

    async def event_generator():
        last_snapshot = ""
        while True:
            job = _jobs.get(job_id)
            if job is None:
                break
            data = job.model_dump_json()
            if data != last_snapshot:
                yield f"data: {data}\n\n"
                last_snapshot = data
            if job.status in ("ready", "failed"):
                break
            await asyncio.sleep(1.0)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.get("/dub/voices")
async def list_voice_presets() -> dict[str, dict[str, str]]:
    return {persona.value: preset for persona, preset in VOICE_PRESETS.items()}