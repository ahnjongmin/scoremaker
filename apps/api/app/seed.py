from __future__ import annotations

from orchestrator_core.instruments import load_builtin_profiles
from orchestrator_core.instruments.loader import profile_sha256
from sqlalchemy.orm import Session

from app.models import InstrumentDefinition


def seed_instruments(db: Session) -> int:
    """Idempotently insert built-in instrument profiles (id, version). Returns number inserted."""
    inserted = 0
    for p in load_builtin_profiles():
        row = db.get(InstrumentDefinition, (p.id, p.version))
        digest = profile_sha256(p)
        if row is None:
            db.add(
                InstrumentDefinition(
                    id=p.id,
                    version=p.version,
                    family=p.family,
                    profile=p.model_dump(mode="json"),
                    profile_sha256=digest,
                )
            )
            inserted += 1
        elif row.profile_sha256 != digest:
            raise RuntimeError(
                f"instrument {p.id} v{p.version} changed without a version bump; increment 'version' in its YAML"
            )
    db.commit()
    return inserted
