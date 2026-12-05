from __future__ import annotations

from fastapi import APIRouter, Depends
from orchestrator_core.instruments.models import InstrumentProfile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import not_found
from app.models import InstrumentDefinition, User
from app.schemas import InstrumentOut
from app.security import get_current_user

router = APIRouter(prefix="/instruments", tags=["instruments"])

# conventional score order: woodwinds, brass, voices, plucked, keyboard, strings
SCORE_ORDER = ["flute", "oboe", "clarinet_bb", "alto_sax", "tenor_sax", "horn_f", "trumpet_bb", "trombone",
               "voice_soprano", "voice_alto", "voice_tenor", "voice_bass", "acoustic_guitar", "electric_bass",
               "piano", "violin", "viola", "cello", "double_bass"]  # fmt: skip
_ORDER = {iid: i for i, iid in enumerate(SCORE_ORDER)}


def _out(r: InstrumentDefinition) -> InstrumentOut:
    prof = InstrumentProfile.model_validate(r.profile)
    return InstrumentOut(id=r.id, version=r.version, family=r.family, profile=r.profile,
                         written_range=prof.written_range.model_dump(), monophonic=prof.is_monophonic)  # fmt: skip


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
    return [_out(r) for r in rows]


@router.get("/{instrument_id}", response_model=InstrumentOut)
def get_instrument(instrument_id: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = latest_active(db).get(instrument_id)
    if r is None:
        raise not_found("Instrument")
    return _out(r)
