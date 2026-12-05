from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.db import get_db
from app.deps import owned_project, primary_source
from app.errors import AppError
from app.models import Job, Project, User
from app.schemas import AssetOut, JobOut, ProjectIn, ProjectList, ProjectOut, ProjectPatch, ProjectProgress
from app.security import get_current_user
from app.storage import get_storage

router = APIRouter(prefix="/projects", tags=["projects"])


def project_out(p: Project) -> ProjectOut:
    pipeline_jobs = [j for j in p.jobs if j.type == "pipeline"]
    analysis_jobs = [j for j in p.jobs if j.type == "analysis"]
    latest: Job | None = pipeline_jobs[-1] if pipeline_jobs else None
    latest_an: Job | None = analysis_jobs[-1] if analysis_jobs else None
    src = primary_source(p)
    return ProjectOut(
        id=p.id,
        title=p.title,
        description=p.description,
        created_at=p.created_at,
        updated_at=p.updated_at,
        progress=ProjectProgress(
            has_source=src is not None,
            has_ensemble=bool(p.ensemble_members),
            has_settings=bool(p.arrangements),
            latest_job_status=latest.status if latest else None,
            has_analysis=any(j.status == "succeeded" for j in analysis_jobs),
            latest_analysis_status=latest_an.status if latest_an else None,
        ),
        latest_job=JobOut.model_validate(latest) if latest else None,
        latest_analysis=JobOut.model_validate(latest_an) if latest_an else None,
        source=AssetOut.model_validate(src) if src else None,
        ensemble_size=len(p.ensemble_members),
    )


_LOAD = (
    selectinload(Project.assets),
    selectinload(Project.ensemble_members),
    selectinload(Project.arrangements),
    selectinload(Project.jobs).selectinload(Job.steps),
)


@router.get("", response_model=ProjectList)
def list_projects(
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectList:
    cond = [Project.owner_id == user.id]
    if q:
        like = f"%{q.lower()}%"
        cond.append(or_(func.lower(Project.title).like(like), func.lower(Project.description).like(like)))
    total = db.scalar(select(func.count()).select_from(Project).where(*cond)) or 0
    rows = db.scalars(
        select(Project).where(*cond).options(*_LOAD).order_by(Project.updated_at.desc()).limit(limit).offset(offset)
    ).all()
    return ProjectList(items=[project_out(p) for p in rows], total=total)


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    count = db.scalar(select(func.count()).select_from(Project).where(Project.owner_id == user.id)) or 0
    if count >= get_settings().max_projects_per_user:
        raise AppError(409, "PROJECT_LIMIT", "Project limit reached")
    p = Project(owner_id=user.id, title=body.title, description=body.description)
    db.add(p)
    db.commit()
    db.refresh(p)
    return project_out(p)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return project_out(owned_project(db, user, project_id))


@router.patch("/{project_id}", response_model=ProjectOut)
def patch_project(
    project_id: uuid.UUID, body: ProjectPatch, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    p = owned_project(db, user, project_id)
    data = body.model_dump(exclude_unset=True)
    if "title" in data and data["title"] is not None:
        p.title = data["title"].strip() or p.title
    if "description" in data:
        p.description = data["description"]
    db.commit()
    db.refresh(p)
    return project_out(p)


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    if any(j.status in ("queued", "running") for j in p.jobs):
        raise AppError(409, "JOB_ACTIVE", "Cancel the running job before deleting the project")
    prefix = f"projects/{p.id}"
    db.delete(p)
    db.commit()
    get_storage().delete_prefix(prefix)
    return Response(status_code=204)


@router.get("/{project_id}/jobs", response_model=list[JobOut])
def project_jobs(project_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    return list(reversed(p.jobs))
