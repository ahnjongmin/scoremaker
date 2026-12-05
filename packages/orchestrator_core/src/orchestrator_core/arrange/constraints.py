"""Per-member playing constraints = instrument profile (current registry version) + the member's resolved settings.

Playability is never judged by the lowest/highest note alone: the spec carries absolute and comfortable ranges,
simultaneous-note limits, shortest note value and notes-per-second limits for the difficulty, leap limits, breath
limits (winds/voices), piano hand span, fret span, divisi and allowed techniques.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from orchestrator_core.instruments import InstrumentRegistry, load_builtin_profiles
from orchestrator_core.instruments.models import InstrumentProfile, ResolvedMember

from .score import TPB

_REGISTRY: InstrumentRegistry | None = None


def registry() -> InstrumentRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = InstrumentRegistry(load_builtin_profiles())
    return _REGISTRY


@dataclass
class MemberSpec:
    index: int
    member_id: str | None
    label: str
    instrument_id: str
    family: str
    difficulty: str
    players: int
    preferred_role: str
    roles_suitable: list[str]
    lo: int  # absolute (user may have narrowed it)
    hi: int
    comfort_lo: int
    comfort_hi: int
    sweet_lo: int
    sweet_hi: int
    poly: int  # max simultaneous notes at this difficulty (resolved)
    min_dur: int  # ticks
    max_nps: float
    max_leap: int
    breath_s: float | None  # max phrase length without a breath
    breath_gap: int  # ticks
    hand_span: int | None  # keyboard
    staves: int
    divisi: bool
    techniques: list[str]
    midi_program: int
    transposition: dict[str, int]
    clef: str
    open_strings: list[int] = field(default_factory=list)
    role_explicit: bool = False  # the user picked the role (vs. the instrument default)
    locked_role: str | None = None
    rest_measures: set[int] = field(default_factory=set)  # 0-based
    forbidden_techniques: set[str] = field(default_factory=set)

    @property
    def is_keyboard(self) -> bool:
        return self.staves >= 2

    @property
    def monophonic(self) -> bool:
        return self.poly <= 1

    @property
    def center(self) -> float:
        return (self.sweet_lo + self.sweet_hi) / 2

    def range_cost(self, p: int) -> float:
        """0 inside the comfortable range, grows outside it; very large outside the absolute range."""
        if p < self.lo or p > self.hi:
            return 100.0 + abs(p - (self.lo if p < self.lo else self.hi))
        if p < self.comfort_lo:
            return 1.0 + 0.5 * (self.comfort_lo - p)
        if p > self.comfort_hi:
            return 1.0 + 0.5 * (p - self.comfort_hi)
        return 0.0

    def resting(self, measure: int) -> bool:
        return measure in self.rest_measures

    def snapshot(self) -> dict[str, Any]:
        return {
            "index": self.index, "member_id": self.member_id, "label": self.label,
            "instrument_id": self.instrument_id, "difficulty": self.difficulty, "players": self.players,
            "range": [self.lo, self.hi], "comfortable": [self.comfort_lo, self.comfort_hi], "poly": self.poly,
            "min_note_ticks": self.min_dur, "max_notes_per_second": self.max_nps, "max_leap": self.max_leap,
            "breath_s": self.breath_s, "hand_span": self.hand_span, "preferred_role": self.preferred_role,
            "locked_role": self.locked_role, "rest_measures": sorted(m + 1 for m in self.rest_measures),
        }  # fmt: skip


def build_spec(index: int, m: ResolvedMember, member_id: str | None = None,
               profile: InstrumentProfile | None = None, role_explicit: bool = False) -> MemberSpec:  # fmt: skip
    p = profile or registry().get(m.instrument_id)
    lvl = m.difficulty
    kb = p.keyboard
    br = p.breath
    return MemberSpec(
        index=index, member_id=member_id, label=m.label, instrument_id=p.id, family=p.family, difficulty=lvl,
        players=m.players, preferred_role=m.role, roles_suitable=list(p.roles_suitable),
        lo=m.range.min, hi=m.range.max,
        comfort_lo=max(m.range.min, m.comfortable.min), comfort_hi=min(m.range.max, m.comfortable.max),
        sweet_lo=max(m.range.min, p.range.sweet_spot.min), sweet_hi=min(m.range.max, p.range.sweet_spot.max),
        poly=m.max_simultaneous,
        min_dur=max(1, round(p.rhythm.min_note_beats[lvl] * TPB)),
        max_nps=p.rhythm.max_notes_per_second[lvl], max_leap=p.idiom.max_leap_semitones[lvl],
        breath_s=br.max_phrase_seconds[lvl] if br else None,
        breath_gap=max(1, round((br.min_breath_gap_beats if br else 0.5) * TPB)),
        hand_span=kb.hand_span_semitones[lvl] if kb else None, staves=p.notation.staves,
        divisi=p.section.divisi and m.players > 1, techniques=list(m.techniques), midi_program=p.midi_program,
        transposition=p.transposition.model_dump(), clef=p.clefs.default, role_explicit=role_explicit,
        open_strings=list(p.strings.open) if p.strings else [],
    )  # fmt: skip


def apply_constraints(specs: list[MemberSpec], constraints: list[dict[str, Any]]) -> list[str]:
    """Attach user constraints (role_lock / rest / technique_forbid) to member specs; returns applied labels."""
    by_id = {s.member_id: s for s in specs if s.member_id}
    applied: list[str] = []
    for c in constraints:
        s = by_id.get(str(c.get("member_id")))
        if s is None:
            applied.append(f"ignored:{c.get('type')}:unknown_member")
            continue
        if c["type"] == "role_lock":
            s.locked_role = c["role"]
            applied.append(f"role_lock:{s.label}:{c['role']}")
        elif c["type"] == "rest":
            a, b = c["measures"]
            s.rest_measures |= set(range(int(a) - 1, int(b)))
            applied.append(f"rest:{s.label}:{a}-{b}")
        elif c["type"] == "technique_forbid":
            s.forbidden_techniques.add(c["technique"])
            applied.append(f"technique_forbid:{s.label}:{c['technique']}")
    return applied
