from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.errors import not_found
from app.models import Arrangement, Artifact, Job, Project, SourceAsset, User


def owned_project(db: Session, user: User, project_id: uuid.UUID) -> Project:
    p = db.get(Project, project_id)
    if p is None or p.owner_id != user.id:  # 404, not 403: do not reveal existence
        raise not_found("Project")
    return p


def owned_asset(db: Session, user: User, asset_id: uuid.UUID) -> SourceAsset:
    a = db.get(SourceAsset, asset_id)
    if a is None or a.owner_id != user.id:
        raise not_found("Asset")
    return a


def owned_arrangement(db: Session, user: User, arrangement_id: uuid.UUID) -> Arrangement:
    a = db.get(Arrangement, arrangement_id)
    if a is None or a.owner_id != user.id:
        raise not_found("Arrangement")
    return a


def owned_job(db: Session, user: User, job_id: uuid.UUID) -> Job:
    j = db.get(Job, job_id)
    if j is None or j.owner_id != user.id:
        raise not_found("Job")
    return j


def owned_artifact(db: Session, user: User, artifact_id: uuid.UUID) -> Artifact:
    a = db.get(Artifact, artifact_id)
    if a is None or a.owner_id != user.id:
        raise not_found("Artifact")
    return a


def primary_source(project: Project) -> SourceAsset | None:
    ready = [a for a in project.assets if a.status == "ready"]
    return ready[-1] if ready else None
