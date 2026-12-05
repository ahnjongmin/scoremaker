"""Symbolic, beat-quantised score used by the arrangement engine (Phase 3).

All positions are integer ticks; ``TPB`` ticks = one beat (the time-signature denominator unit). The engine never
works in seconds: the analysis IR is quantised once (``quantize.py``) and the arranged result is converted back to
an IR (``to_ir.py``) and to MusicXML/MIDI (``export``).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Literal

TPB = 12  # ticks per beat: divisible by 4 (16ths) and 3 (8th-note triplets)
GRID = TPB // 4  # default quantisation grid = 16th note (in 4/4)

_ids = itertools.count(1)


def nid(prefix: str = "n") -> str:
    return f"{prefix}{next(_ids)}"


@dataclass
class SNote:
    pitch: int
    start: int
    dur: int
    vel: int = 80
    id: str = field(default_factory=nid)
    src: tuple[str, ...] = ()  # ids of source notes (IR note ids or oracle ids)
    conf: float = 1.0

    @property
    def end(self) -> int:
        return self.start + self.dur


@dataclass
class ChordSpan:
    start: int
    end: int
    root: int | None  # pitch class, None = no chord
    quality: str  # maj | min | 7 | maj7 | min7 | dim
    label: str
    bass: int | None = None
    conf: float = 1.0


@dataclass
class SectionSpan:
    start_measure: int  # 0-based, inclusive
    end_measure: int  # inclusive
    label: str
    function: str = "other"


@dataclass
class SourceScore:
    """Quantised view of the original music (from an analysis IR or, for evaluation, from ground truth)."""

    title: str
    beats_per_bar: int
    beat_unit: int  # time-signature denominator
    bpm: float
    n_measures: int
    key_tonic: int  # pitch class
    key_mode: Literal["major", "minor"]
    melody: list[SNote]
    bass: list[SNote]
    harmony: list[SNote]
    chords: list[ChordSpan]
    sections: list[SectionSpan]
    origin: Literal["analysis", "oracle"] = "analysis"
    source_ir_id: str | None = None
    quality: dict[str, float] = field(default_factory=dict)  # confidence summary of the source (analysis only)
    notes_dropped: dict[str, int] = field(default_factory=dict)  # quantisation drops (low confidence, overlaps)
    beat_seconds: list[float] = field(default_factory=list)  # audio time of every beat (tick k*TPB), for evaluation

    @property
    def measure_ticks(self) -> int:
        return self.beats_per_bar * TPB

    @property
    def total_ticks(self) -> int:
        return self.n_measures * self.measure_ticks

    def seconds_per_tick(self) -> float:
        return 60.0 / self.bpm / TPB

    def seconds_at(self, tick: int) -> float:
        """Audio time of a tick through the source beat grid (constant tempo when the grid is unknown)."""
        bs = self.beat_seconds
        if len(bs) < 2:
            return tick * self.seconds_per_tick()
        k, r = divmod(tick, TPB)
        if k >= len(bs) - 1:
            return bs[-1] + (tick - (len(bs) - 1) * TPB) * (bs[-1] - bs[-2]) / TPB
        return bs[k] + r / TPB * (bs[k + 1] - bs[k])

    def chord_at(self, tick: int) -> ChordSpan | None:
        for c in self.chords:
            if c.start <= tick < c.end:
                return c
        return None

    def section_of_measure(self, m: int) -> int:
        for i, s in enumerate(self.sections):
            if s.start_measure <= m <= s.end_measure:
                return i
        return max(0, len(self.sections) - 1)

    def all_notes(self) -> list[SNote]:
        return self.melody + self.bass + self.harmony


Op = Literal["copy", "octave_shift", "split", "merge", "revoice", "generated_texture", "generated_counterline",
             "simplified", "transposed", "auto_fix"]  # fmt: skip


@dataclass
class ANote:
    """A note of the arranged score."""

    pitch: int  # concert pitch
    start: int
    dur: int
    vel: int = 80
    op: Op = "copy"
    src: tuple[str, ...] = ()
    octave_shift: int = 0
    generator: str | None = None
    staff: int = 1  # piano: 1 = right hand, 2 = left hand
    voice: int = 1
    layer: str = ""  # melody | bass | harmony | counter | texture
    id: str = field(default_factory=lambda: nid("a"))

    @property
    def end(self) -> int:
        return self.start + self.dur


@dataclass
class ArrangedPart:
    member_index: int
    member_id: str | None
    instrument_id: str
    label: str
    roles_by_section: list[str]
    notes: list[ANote] = field(default_factory=list)


@dataclass
class ChangeEntry:
    """One entry of the change history: what happened to an original note (or a generated one) and why."""

    source_id: str | None
    layer: str  # melody | bass | harmony
    action: Literal["kept", "octave_shifted", "moved", "split", "simplified", "merged", "dropped", "generated",
                    "revoiced", "auto_fixed"]  # fmt: skip
    reason: str
    part: str | None = None
    measure: int | None = None
    pitch_before: int | None = None
    pitch_after: int | None = None


@dataclass
class ArrangedScore:
    source: SourceScore
    parts: list[ArrangedPart]
    changes: list[ChangeEntry] = field(default_factory=list)
    transpose: int = 0  # semitones applied to the whole piece (key change setting)
    tempo_bpm: float | None = None

    def part_notes(self, i: int) -> list[ANote]:
        return self.parts[i].notes
