from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import not_found
from app.models import InstrumentDefinition, User
from app.schemas import InstrumentOut
from app.security import get_current_user

router = APIRouter(prefix="/instruments", tags=["instruments"])

_ORDER = {"flute": 0, "violin": 1, "viola": 2, "cello": 3, "piano": 4}


def latest_active(db: Session) -> dict[str, InstrumentDefinition]:
    rows = db.scalars(select(InstrumentDefinition).where(InstrumentDefinition.is_active.is_(True))).all()
    latest: dict[str, InstrumentDefinition] = {}
    for r in rows:
        if r.id not in latest or r.version > latest[r.id].version:
            latest[r.id] = r
    return latest


@router.get("", response_model=list[InstrumentOut])
def list_instruments(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = sorted(latest_active(db).values(), key=lambda r: (_ORDER.get(r.id, 99), r.id))
    return [InstrumentOut(id=r.id, version=r.version, family=r.family, profile=r.profile) for r in rows]


@router.get("/{instrument_id}", response_model=InstrumentOut)
def get_instrument(instrument_id: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = latest_active(db).get(instrument_id)
    if r is None:
        raise not_found("Instrument")
    return InstrumentOut(id=r.id, version=r.version, family=r.family, profile=r.profile)
