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
        pipeline_name = job.pipeline_name

    try:
        # the pipeline chosen when the job was created (arrangement engine when an analysis exists, else mock)
        pipeline = get_pipeline(pipeline_name, s.app_env, s.mock_step_delay_s)
        if pipeline.execution_mode != expected_mode:
            raise RuntimeError("pipeline execution mode changed since job creation")
        ensemble = [
            ResolvedMember.model_validate({k: v for k, v in m.items() if k != "member_id"}) for m in snap["ensemble"]
        ]
        ir_json = None
        if snap.get("analysis"):
            ir_json = get_storage().path(snap["analysis"]["storage_key"]).read_text("utf-8")
        ctx = PipelineContext(
            input_kind=snap["source"]["kind"],
            input_sha256=snap["source"]["sha256"],
            input_duration_s=snap["source"]["duration_s"],
            ensemble=ensemble,
            settings=snap["arrangement"],
            project_title=project_title,
            seed=snap["arrangement"].get("seed", 0),
            analysis_ir_json=ir_json,
            member_ids=tuple(str(m.get("member_id")) for m in snap["ensemble"]),
            member_roles_explicit=tuple(snap.get("member_roles_explicit") or ()),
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


# ---------------------------------------------------------------- Phase 2: audio analysis
def _analyze(*args: Any, **kwargs: Any) -> Any:
    """Indirection so tests can substitute the (heavy) analysis function."""
    from orchestrator_core.audio.analyze import analyze

    return analyze(*args, **kwargs)


def execute_analysis_job(job_id: str) -> None:
    import shutil
    import tempfile
    from pathlib import Path

    from orchestrator_core.audio.analyze import AnalysisOptions, Cancelled
    from orchestrator_core.audio.errors import AnalysisError

    from app.models import SourceAsset

    s = get_settings()
    jid = uuid.UUID(job_id)
    sm = get_sessionmaker()
    storage = get_storage()
    with sm() as db:
        job = db.get(Job, jid)
        if job is None or job.status != "queued":
            log.info("analysis job %s not runnable (%s)", job_id, None if job is None else job.status)
            return
        asset = db.get(SourceAsset, job.asset_id) if job.asset_id else None
        if asset is None or not storage.exists(asset.storage_key):
            _fail(db, job, "SOURCE_MISSING", "The source file is no longer available")
            return
        job.status, job.started_at = "running", _now()
        db.commit()
        src_path = storage.path(asset.storage_key)
        asset_id = str(asset.id)
        opts = job.settings_snapshot.get("options", {})

    Path(s.analysis_workdir).mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix=f"an-{job_id[:8]}-", dir=s.analysis_workdir))
    try:
        options = AnalysisOptions(
            separate=bool(opts.get("separate", True)),
            separation_model=str(opts.get("separation_model", s.analysis_separation_model)),
            compare_models=bool(opts.get("compare_models", False)),
            input_class_hint=opts.get("input_class_hint"),
        )
        out = _analyze(src_path, workdir, options=options, reporter=DbReporter(jid), asset_id=asset_id)
        with sm() as db:
            job = db.get(Job, jid)
            if job is None or job.status == "cancelled":
                return
            for f in out.files:
                art_id = uuid.uuid4()
                key = f"projects/{job.project_id}/jobs/{job.id}/{art_id}-{f.filename}"
                with f.path.open("rb") as fh:
                    size, digest = storage.save_stream(key, fh)
                db.add(Artifact(id=art_id, job_id=job.id, project_id=job.project_id, owner_id=job.owner_id,
                                kind=f.kind, filename=f.filename, media_type=f.media_type, storage_key=key,
                                size_bytes=size, sha256=digest, execution_mode="production"))  # fmt: skip
            job.result = out.summary
            job.status, job.progress, job.finished_at = "succeeded", 100, _now()
            db.commit()
    except Cancelled:
        log.info("analysis job %s cancelled", job_id)
    except AnalysisError as e:
        log.warning("analysis job %s failed: %s %s", job_id, e.code, e.message)
        with sm() as db:
            job = db.get(Job, jid)
            if job is not None and job.status == "running":
                _fail(db, job, e.code, e.message)
    except Exception:
        log.exception("analysis job %s crashed", job_id)
        with sm() as db:
            job = db.get(Job, jid)
            if job is not None and job.status == "running":
                _fail(db, job, "ANALYSIS_ERROR", "Analysis failed due to an internal error")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@celery_app.task(name="analysis.run", bind=True, max_retries=0)
def run_analysis_job(self, job_id: str) -> None:  # noqa: ARG001
    execute_analysis_job(job_id)
