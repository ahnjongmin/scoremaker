from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends
from orchestrator_core.pipeline import MockNotAllowedError, get_pipeline
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import owned_arrangement, owned_project, primary_source
from app.errors import AppError
from app.models import Arrangement, Job, JobStep, User
from app.schemas import ArrangementIn, ArrangementOut, ArrangementSettings, JobDetailOut
from app.security import get_current_user

log = logging.getLogger("app.arrangements")
router = APIRouter(tags=["arrangements"])


def _validate_constraints(settings: ArrangementSettings, member_ids: set[uuid.UUID]) -> None:
    for i, c in enumerate(settings.constraints):
        if c.member_id not in member_ids:
            raise AppError(
                422,
                "INVALID_CONSTRAINT",
                "Constraint references an instrument not in the ensemble",
                {"errors": [{"loc": ["settings", "constraints", i, "member_id"], "msg": "unknown member"}]},
            )


def _latest_analysis_ir(p, source_id: uuid.UUID) -> dict[str, str] | None:  # noqa: ANN001
    done = [j for j in p.jobs if j.type == "analysis" and j.status == "succeeded" and j.asset_id == source_id]
    for j in reversed(done):
        art = next((a for a in j.artifacts if a.kind == "ir"), None)
        if art is not None:
            return {"job_id": str(j.id), "artifact_id": str(art.id), "storage_key": art.storage_key}
    return None


@router.get("/projects/{project_id}/arrangements", response_model=list[ArrangementOut])
def list_arrangements(project_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return owned_project(db, user, project_id).arrangements


@router.post("/projects/{project_id}/arrangements", response_model=ArrangementOut, status_code=201)
def create_arrangement(
    project_id: uuid.UUID, body: ArrangementIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    p = owned_project(db, user, project_id)
    _validate_constraints(body.settings, {m.id for m in p.ensemble_members})
    a = Arrangement(
        project_id=p.id, owner_id=user.id, name=body.name.strip(), settings=body.settings.model_dump(mode="json")
    )
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


@router.get("/arrangements/{arrangement_id}", response_model=ArrangementOut)
def get_arrangement(arrangement_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return owned_arrangement(db, user, arrangement_id)


@router.put("/arrangements/{arrangement_id}", response_model=ArrangementOut)
def update_arrangement(
    arrangement_id: uuid.UUID,
    body: ArrangementIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    a = owned_arrangement(db, user, arrangement_id)
    _validate_constraints(body.settings, {m.id for m in a.project.ensemble_members})
    a.name = body.name.strip()
    a.settings = body.settings.model_dump(mode="json")
    db.commit()
    db.refresh(a)
    return a


@router.post("/arrangements/{arrangement_id}/run", response_model=JobDetailOut, status_code=202)
def run_arrangement(arrangement_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_settings()
    a = owned_arrangement(db, user, arrangement_id)
    p = a.project
    src = primary_source(p)
    if src is None:
        raise AppError(409, "NO_SOURCE", "Upload an audio, MIDI or MusicXML file first")
    if not p.ensemble_members:
        raise AppError(409, "NO_ENSEMBLE", "Configure at least one instrument first")
    settings = ArrangementSettings.model_validate(a.settings)
    _validate_constraints(settings, {m.id for m in p.ensemble_members})
    active = db.scalar(select(Job.id).where(Job.owner_id == user.id, Job.status.in_(("queued", "running"))).limit(1))
    if active is not None:
        raise AppError(409, "JOB_ACTIVE", "You already have a job in progress", {"job_id": str(active)})
    # Phase 3: the real arrangement engine runs on the latest successful analysis of the current source.
    analysis = _latest_analysis_ir(p, src.id)
    if analysis is not None:
        pipeline = get_pipeline("arrange", s.app_env)
    elif s.pipeline_profile == "mock" and s.app_env != "production":
        pipeline = get_pipeline("mock", s.app_env, s.mock_step_delay_s)  # dev/test only, labelled MOCK
    else:
        if s.app_env == "production" and s.pipeline_profile == "mock":
            try:
                get_pipeline("mock", s.app_env)
            except MockNotAllowedError as e:
                raise AppError(409, "MOCK_NOT_ALLOWED", str(e)) from None
        raise AppError(409, "NO_ANALYSIS", "Run the audio analysis first: the arrangement is built from it")

    job = Job(
        owner_id=user.id,
        project_id=p.id,
        arrangement_id=a.id,
        asset_id=src.id,
        type="pipeline",
        status="queued",
        progress=0,
        execution_mode=pipeline.execution_mode,
        pipeline_name=pipeline.name,
        pipeline_version=pipeline.version,
        settings_snapshot={
            "arrangement": settings.model_dump(mode="json"),
            "ensemble": [{"member_id": str(m.id), **m.resolved} for m in p.ensemble_members],
            "member_roles_explicit": [bool((m.config or {}).get("role")) for m in p.ensemble_members],
            "analysis": analysis,
            "source": {
                "id": str(src.id),
                "kind": src.kind,
                "format": src.format,
                "sha256": src.sha256,
                "duration_s": src.duration_s,
            },
        },
        steps=[
            JobStep(position=i, key=st.key, weight=st.weight, status="pending") for i, st in enumerate(pipeline.steps)
        ],
    )
    db.add(job)
    db.commit()

    from app.worker.tasks import run_pipeline_job

    try:
        res = run_pipeline_job.apply_async(args=[str(job.id)], task_id=str(job.id))
        job.celery_task_id = res.id
        db.commit()
    except Exception as e:  # broker unavailable
        log.exception("failed to enqueue job")
        db.refresh(job)
        job.status, job.error_code, job.error_message = "failed", "QUEUE_UNAVAILABLE", "Task queue unavailable"
        db.commit()
        raise AppError(503, "QUEUE_UNAVAILABLE", "Task queue is unavailable, please retry later") from e
    db.refresh(job)
    return job
