from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from orchestrator_core.instruments import InstrumentProfile, resolve_member
from orchestrator_core.instruments.models import OverrideError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import owned_project
from app.errors import AppError
from app.models import EnsembleMember, Project, User
from app.routers.instruments import latest_active
from app.schemas import EnsembleIn, EnsembleMemberOut, EnsembleOut
from app.security import get_current_user

router = APIRouter(tags=["ensembles"])


def _out(p: Project) -> EnsembleOut:
    return EnsembleOut(
        project_id=p.id,
        members=[
            EnsembleMemberOut(id=m.id, position=m.position, config=m.config, resolved=m.resolved)
            for m in p.ensemble_members
        ],
    )


@router.get("/projects/{project_id}/ensemble", response_model=EnsembleOut)
def get_ensemble(project_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _out(owned_project(db, user, project_id))


@router.put("/projects/{project_id}/ensemble", response_model=EnsembleOut)
def put_ensemble(
    project_id: uuid.UUID, body: EnsembleIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    p = owned_project(db, user, project_id)
    if any(j.status in ("queued", "running") for j in p.jobs):
        raise AppError(409, "JOB_ACTIVE", "A job is running for this project")
    instruments = latest_active(db)
    resolved = []
    for i, cfg in enumerate(body.members):
        row = instruments.get(cfg.instrument_id)
        if row is None:
            raise AppError(
                422,
                "UNKNOWN_INSTRUMENT",
                f"Unknown instrument '{cfg.instrument_id}'",
                {"errors": [{"loc": ["members", i, "instrument_id"], "msg": "unknown instrument"}]},
            )
        try:
            r = resolve_member(InstrumentProfile.model_validate(row.profile), cfg, locale=user.locale)
        except OverrideError as e:
            raise AppError(
                422, "INVALID_OVERRIDE", str(e), {"errors": [{"loc": ["members", i, "overrides"], "msg": str(e)}]}
            ) from None
        resolved.append((row, cfg, r))

    # keep member ids stable when an instrument stays at the same position (constraints reference them)
    old = {m.position: m for m in p.ensemble_members}
    keep_ids = {pos: m.id for pos, m in old.items()}
    p.ensemble_members.clear()
    db.flush()
    for i, (row, cfg, r) in enumerate(resolved):
        same = old.get(i) is not None and old[i].instrument_id == row.id
        p.ensemble_members.append(
            EnsembleMember(
                id=keep_ids[i] if same else uuid.uuid4(),
                position=i,
                instrument_id=row.id,
                instrument_version=row.version,
                config=cfg.model_dump(mode="json"),
                resolved=r.model_dump(mode="json"),
            )
        )
    db.commit()
    db.refresh(p)
    return _out(p)
