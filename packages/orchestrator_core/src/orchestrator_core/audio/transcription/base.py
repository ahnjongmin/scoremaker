from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:
    import numpy as np


@dataclass
class NoteEvent:
    pitch: int  # MIDI number, concert pitch
    onset_s: float
    offset_s: float
    velocity: int  # 1..127 (estimated from model amplitude / loudness)
    confidence: float  # 0..1, model-derived (uncalibrated unless stated)
    cents: float = 0.0  # mean deviation from the equal-tempered pitch (monophonic models)

    @property
    def duration_s(self) -> float:
        return self.offset_s - self.onset_s


@dataclass
class Transcription:
    model: str
    model_version: str
    kind: Literal["polyphonic", "monophonic"]
    stem: str  # source the model ran on: "mix", "vocals", "bass", "other", ...
    notes: list[NoteEvent]
    runtime_s: float
    params: dict[str, Any] = field(default_factory=dict)

    def stats(self) -> dict[str, Any]:
        """Polyphony and range statistics (sampled every 50 ms over sounding time)."""
        if not self.notes:
            return {"note_count": 0, "polyphony_mean": 0.0, "polyphony_max": 0, "pitch_min": None,
                    "pitch_max": None, "confidence_mean": None}  # fmt: skip
        end = max(n.offset_s for n in self.notes)
        step = 0.05
        counts: list[int] = []
        t = 0.0
        ordered = sorted(self.notes, key=lambda n: n.onset_s)
        while t < end:
            c = sum(1 for n in ordered if n.onset_s <= t < n.offset_s)
            if c:
                counts.append(c)
            t += step
        hist: dict[str, int] = {}
        for c in counts:
            key = str(min(c, 6)) if c < 6 else "6+"
            hist[key] = hist.get(key, 0) + 1
        total = len(counts) or 1
        return {
            "note_count": len(self.notes),
            "polyphony_mean": round(sum(counts) / total, 3),
            "polyphony_max": max(counts) if counts else 0,
            "polyphony_hist": {k: round(v / total, 3) for k, v in sorted(hist.items())},
            "pitch_min": min(n.pitch for n in self.notes),
            "pitch_max": max(n.pitch for n in self.notes),
            "confidence_mean": round(sum(n.confidence for n in self.notes) / len(self.notes), 3),
        }

    def to_dict(self, with_notes: bool = True) -> dict[str, Any]:
        d: dict[str, Any] = {k: v for k, v in asdict(self).items() if k != "notes"}
        d["stats"] = self.stats()
        if with_notes:
            d["notes"] = [asdict(n) for n in self.notes]
        return d


class Transcriber(Protocol):
    name: str
    kind: Literal["polyphonic", "monophonic"]

    @property
    def version(self) -> str: ...

    def transcribe(self, audio: np.ndarray, sr: int, stem: str = "mix") -> Transcription: ...


def pkg_version(dist: str) -> str:
    try:
        from importlib.metadata import version

        return version(dist)
    except Exception:  # noqa: BLE001
        return "unknown"
