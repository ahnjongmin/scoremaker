"""Celery tasks. The API only enqueues; all heavy work happens here so the web API never blocks."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from orchestrator_core.instruments.models import ResolvedMember
from orchestrator_core.pipeline import PipelineCancelled, PipelineContext, get_pipeline
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_sessionmaker
from app.models import Artifact, Job, JobStep
from app.storage import get_storage
from app.worker.celery_app import celery_app

log = logging.getLogger("app.worker")


def _now() -> datetime:
    return datetime.now(UTC)


class DbReporter:
    """Persists step progress; each update is its own short transaction so the UI sees it immediately."""

    def __init__(self, job_id: uuid.UUID) -> None:
        self.job_id = job_id
        self.sm = get_sessionmaker()

    def _update(self, key: str, status: str, metrics: dict[str, Any] | None = None) -> None:
        with self.sm() as db:
            job = db.get(Job, self.job_id)
            if job is None or job.status == "cancelled":
                return
            step: JobStep = next(s for s in job.steps if s.key == key)
            step.status = status
            if status == "running":
                step.started_at = _now()
            else:
                step.finished_at = _now()
                step.metrics = metrics or {}
                step.execution_mode = (metrics or {}).get("execution_mode", job.execution_mode)
            total = sum(s.weight for s in job.steps) or 1
            done = sum(s.weight for s in job.steps if s.status in ("succeeded", "skipped"))
            job.progress = round(100 * done / total, 2)
            db.commit()

    def step_started(self, key: str) -> None:
        self._update(key, "running")

    def step_finished(self, key: str, metrics: dict[str, Any] | None = None) -> None:
        self._update(key, "succeeded", metrics)

    def is_cancelled(self) -> bool:
        with self.sm() as db:
            job = db.get(Job, self.job_id)
            return job is None or job.status == "cancelled"


def _fail(db: Session, job: Job, code: str, message: str) -> None:
    job.status, job.error_code, job.error_message, job.finished_at = "failed", code, message, _now()
    for st in job.steps:
        if st.status == "running":
            st.status = "failed"
        elif st.status == "pending":
            st.status = "skipped"
    db.commit()


def execute_job(job_id: str) -> None:
    s = get_settings()
    jid = uuid.UUID(job_id)
    sm = get_sessionmaker()
    with sm() as db:
        job = db.get(Job, jid)
        if job is None:
            log.warning("job %s not found", job_id)
            return
        if job.status != "queued":
            log.info("job %s is %s; skipping", job_id, job.status)
            return
        job.status, job.started_at = "running", _now()
        db.commit()
        snap = job.settings_snapshot
        project_title = job.project.title
        expected_mode = job.execution_mode

    try:
        pipeline = get_pipeline(s.pipeline_profile, s.app_env, s.mock_step_delay_s)
        if pipeline.execution_mode != expected_mode:
            raise RuntimeError("pipeline execution mode changed since job creation")
        ensemble = [
            ResolvedMember.model_validate({k: v for k, v in m.items() if k != "member_id"}) for m in snap["ensemble"]
        ]
        ctx = PipelineContext(
            input_kind=snap["source"]["kind"],
            input_sha256=snap["source"]["sha256"],
            input_duration_s=snap["source"]["duration_s"],
            ensemble=ensemble,
            settings=snap["arrangement"],
            project_title=project_title,
            seed=snap["arrangement"].get("seed", 0),
        )
        result = pipeline.run(ctx, DbReporter(jid))
    except PipelineCancelled:
        log.info("job %s cancelled", job_id)
        return
    except Exception:
        log.exception("job %s failed", job_id)
        with sm() as db:
            job = db.get(Job, jid)
            if job is not None and job.status == "running":
                _fail(db, job, "PIPELINE_ERROR", "Processing failed due to an internal error")
        return

    storage = get_storage()
    with sm() as db:
        job = db.get(Job, jid)
        if job is None or job.status == "cancelled":
            return
        for art in result.artifacts:
            art_id = uuid.uuid4()
            key = f"projects/{job.project_id}/jobs/{job.id}/{art_id}-{art.filename}"
            size, digest = storage.save_bytes(key, art.content)
            db.add(
                Artifact(
                    id=art_id,
                    job_id=job.id,
                    project_id=job.project_id,
                    owner_id=job.owner_id,
                    kind=art.kind,
                    filename=art.filename,
                    media_type=art.media_type,
                    storage_key=key,
                    size_bytes=size,
                    sha256=digest,
                    execution_mode=result.execution_mode,
                )
            )
        job.result = {**result.summary, "pipeline": {"name": result.pipeline_name, "version": result.pipeline_version}}
        job.status, job.progress, job.finished_at = "succeeded", 100, _now()
        db.commit()


@celery_app.task(name="pipeline.run", bind=True, max_retries=0)
def run_pipeline_job(self, job_id: str) -> None:  # noqa: ARG001
    execute_job(job_id)
