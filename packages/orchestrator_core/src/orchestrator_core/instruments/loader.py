from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from importlib import resources

import yaml

from .models import InstrumentProfile


def profile_sha256(profile: InstrumentProfile) -> str:
    canonical = json.dumps(profile.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


@lru_cache(maxsize=1)
def load_builtin_profiles() -> tuple[InstrumentProfile, ...]:
    data_dir = resources.files("orchestrator_core.instruments") / "data"
    profiles = []
    for entry in sorted(data_dir.iterdir(), key=lambda e: e.name):
        if entry.name.endswith(".yaml"):
            raw = yaml.safe_load(entry.read_text(encoding="utf-8"))
            profiles.append(InstrumentProfile.model_validate(raw))
    ids = [p.id for p in profiles]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate instrument ids")
    return tuple(profiles)


class InstrumentRegistry:
    def __init__(self, profiles: tuple[InstrumentProfile, ...] | None = None) -> None:
        self._by_id = {p.id: p for p in (profiles or load_builtin_profiles())}

    def get(self, instrument_id: str) -> InstrumentProfile:
        try:
            return self._by_id[instrument_id]
        except KeyError:
            raise KeyError(f"unknown instrument: {instrument_id}") from None

    def all(self) -> list[InstrumentProfile]:
        return list(self._by_id.values())
