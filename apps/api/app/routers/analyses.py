"""Phase 2 — audio analysis jobs (real models; see orchestrator_core.audio)."""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends
from orchestrator_core.audio.analyze import PIPELINE_NAME, PIPELINE_VERSION, STEPS
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import owned_project, primary_source
from app.errors import AppError
from app.models import Job, JobStep, User
from app.schemas import AnalysisIn, JobDetailOut, JobOut
from app.security import get_current_user

log = logging.getLogger("app.analyses")
router = APIRouter(tags=["analysis"])


def _analysis_jobs(project_jobs: list[Job]) -> list[Job]:
    return [j for j in project_jobs if j.type == "analysis"]


@router.post("/projects/{project_id}/analyses", response_model=JobDetailOut, status_code=202)
def start_analysis(
    project_id: uuid.UUID,
    body: AnalysisIn | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = get_settings()
    body = body or AnalysisIn()
    if s.analysis_profile == "disabled":
        raise AppError(503, "ANALYSIS_DISABLED", "Audio analysis is not enabled on this server")
    p = owned_project(db, user, project_id)
    src = primary_source(p)
    if src is None:
        raise AppError(409, "NO_SOURCE", "Upload an audio file first")
    if src.kind != "audio":
        raise AppError(
            422, "UNSUPPORTED_INPUT", "Audio analysis applies to audio files; MIDI/MusicXML import is Phase 3"
        )
    active = db.scalar(select(Job.id).where(Job.owner_id == user.id, Job.status.in_(("queued", "running"))).limit(1))
    if active is not None:
        raise AppError(409, "JOB_ACTIVE", "You already have a job in progress", {"job_id": str(active)})

    job = Job(
        owner_id=user.id,
        project_id=p.id,
        asset_id=src.id,
        type="analysis",
        status="queued",
        progress=0,
        execution_mode="production",
        pipeline_name=PIPELINE_NAME,
        pipeline_version=PIPELINE_VERSION,
        settings_snapshot={
            "options": {**body.model_dump(mode="json"), "separation_model": s.analysis_separation_model},
            "source": {
                "id": str(src.id),
                "kind": src.kind,
                "format": src.format,
                "sha256": src.sha256,
                "duration_s": src.duration_s,
                "filename": src.original_filename,
            },  # fmt: skip
        },
        steps=[JobStep(position=i, key=k, weight=w, status="pending") for i, (k, w) in enumerate(STEPS)],
    )
    db.add(job)
    db.commit()

    from app.worker.tasks import run_analysis_job

    try:
        res = run_analysis_job.apply_async(args=[str(job.id)], task_id=str(job.id))
        job.celery_task_id = res.id
        db.commit()
    except Exception as e:  # broker unavailable
        log.exception("failed to enqueue analysis job")
        db.refresh(job)
        job.status, job.error_code, job.error_message = "failed", "QUEUE_UNAVAILABLE", "Task queue unavailable"
        db.commit()
        raise AppError(503, "QUEUE_UNAVAILABLE", "Task queue is unavailable, please retry later") from e
    db.refresh(job)
    return job


@router.get("/projects/{project_id}/analyses", response_model=list[JobOut])
def list_analyses(project_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    return list(reversed(_analysis_jobs(p.jobs)))


@router.get("/projects/{project_id}/analysis", response_model=JobDetailOut)
def latest_analysis(project_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The most recent *successful* analysis of the project's current source file."""
    p = owned_project(db, user, project_id)
    src = primary_source(p)
    done = [j for j in _analysis_jobs(p.jobs) if j.status == "succeeded" and src is not None and j.asset_id == src.id]
    if not done:
        raise AppError(404, "NO_ANALYSIS", "No completed analysis for the current source file")
    return done[-1]
