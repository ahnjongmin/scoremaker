from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.db import get_db, get_sessionmaker
from app.deps import owned_artifact, owned_job
from app.errors import AppError
from app.models import Job, User
from app.schemas import JobDetailOut, JobOut
from app.security import get_current_user
from app.storage import get_storage

router = APIRouter(tags=["jobs"])
TERMINAL = {"succeeded", "failed", "cancelled"}


@router.get("/jobs/{job_id}", response_model=JobDetailOut)
def get_job(job_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return owned_job(db, user, job_id)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = owned_job(db, user, job_id)
    if job.status in TERMINAL:
        raise AppError(409, "JOB_FINISHED", f"Job already {job.status}")
    job.status = "cancelled"
    job.finished_at = datetime.now(UTC)
    for st in job.steps:
        if st.status in ("pending", "running"):
            st.status = "skipped"
    db.commit()
    try:  # best effort: drop it from the queue if not started yet
        from app.worker.celery_app import celery_app

        celery_app.control.revoke(str(job.id))
    except Exception:  # noqa: S110 - broker may be down; worker also checks DB status
        pass
    db.refresh(job)
    return job


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: uuid.UUID, request: Request, user: User = Depends(get_current_user)):
    """Server-Sent Events stream of job progress (polls the DB; ends on a terminal state)."""
    with get_sessionmaker()() as db:
        owned_job(db, user, job_id)

    async def stream():
        last = None
        for _ in range(3600):  # hard cap ~30 min at 0.5s
            if await request.is_disconnected():
                break
            with get_sessionmaker()() as db:
                job = db.get(Job, job_id)
                payload = JobOut.model_validate(job).model_dump(mode="json")
            data = json.dumps(payload)
            if data != last:
                yield f"event: job\ndata: {data}\n\n"
                last = data
            if payload["status"] in TERMINAL:
                yield f"event: done\ndata: {json.dumps({'status': payload['status']})}\n\n"
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    )


@router.get("/artifacts/{artifact_id}/download")
def download_artifact(artifact_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = owned_artifact(db, user, artifact_id)
    storage = get_storage()
    if not storage.exists(a.storage_key):
        raise AppError(404, "NOT_FOUND", "File is no longer available")
    return FileResponse(
        storage.path(a.storage_key),
        media_type=a.media_type,
        filename=a.filename,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Execution-Mode": a.execution_mode,
        },
    )
