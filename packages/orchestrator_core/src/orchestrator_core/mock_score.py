"""Placeholder score used ONLY by the mock pipeline (TEMPORARY, Phase 1)."""

from __future__ import annotations

from dataclasses import dataclass, field

from orchestrator_core.instruments.models import PitchRange, ResolvedMember

MOCK_NOTICE = (
    "MOCK TEST DATA — 실제 분석/편곡 결과가 아닙니다. Not derived from your audio. "
    "Real analysis models are connected in Phase 2."
)

DIVISIONS = 4  # per quarter note
BAR = 4 * DIVISIONS

# I-vi-IV-V-I-vi-V-I in C major: pitch classes (root first)
PROGRESSION: list[tuple[str, tuple[int, ...]]] = [
    ("C", (0, 4, 7)),
    ("Am", (9, 0, 4)),
    ("F", (5, 9, 0)),
    ("G", (7, 11, 2)),
    ("C", (0, 4, 7)),
    ("Am", (9, 0, 4)),
    ("G", (7, 11, 2)),
    ("C", (0, 4, 7)),
]
# Melody around C5 (quarter notes), last bar a whole note
MELODY = [
    [76, 79, 76, 72],
    [69, 72, 71, 69],
    [69, 67, 65, 69],
    [67, 71, 74, 71],
    [76, 79, 84, 79],
    [81, 76, 81, 84],
    [83, 79, 74, 71],
    [72],
]


@dataclass
class Event:
    pitches: list[int]  # empty = rest
    dur: int  # divisions


@dataclass
class Staff:
    clef: str
    measures: list[list[Event]] = field(default_factory=list)


@dataclass
class Part:
    id: str
    name: str
    abbrev: str
    instrument_id: str
    role: str
    midi_program: int
    staves: list[Staff]


@dataclass
class Score:
    title: str
    subtitle: str
    tempo_bpm: int
    beats: int
    beat_type: int
    key_fifths: int
    parts: list[Part]
    divisions: int = DIVISIONS


def _fit_pc(pc: int, rng: PitchRange, target: int) -> int:
    candidates = [m for m in range(rng.min, rng.max + 1) if m % 12 == pc]
    if not candidates:
        return min(max(target, rng.min), rng.max)
    return min(candidates, key=lambda m: abs(m - target))


def _octave_fit(line: list[int], comfortable: PitchRange) -> int:
    def score(k: int) -> tuple[int, int]:
        notes = [p + 12 * k for p in line]
        inside = sum(comfortable.min <= p <= comfortable.max for p in notes)
        center = (comfortable.min + comfortable.max) / 2
        dist = int(abs(sum(notes) / len(notes) - center))
        return (inside, -dist)

    return max(range(-4, 4), key=score)


def _clamp_oct(p: int, rng: PitchRange) -> int:
    while p < rng.min:
        p += 12
    while p > rng.max:
        p -= 12
    return p


def _clef_for(member: ResolvedMember, center: int) -> str:
    if member.instrument_id == "viola":
        return "alto"
    return "treble" if center >= 57 else "bass"


def _melody(member: ResolvedMember) -> list[list[Event]]:
    flat = [p for bar in MELODY for p in bar]
    k = _octave_fit(flat, member.comfortable)
    out = []
    for bar in MELODY:
        dur = BAR // len(bar)
        out.append([Event([_clamp_oct(p + 12 * k, member.range)], dur) for p in bar])
    return out


def _bass(member: ResolvedMember) -> list[list[Event]]:
    low = member.comfortable.min + 3
    out = []
    for _, pcs in PROGRESSION:
        root = _fit_pc(pcs[0], member.comfortable, low)
        fifth = _fit_pc((pcs[0] + 7) % 12, member.comfortable, root + 7)
        out.append([Event([root], BAR // 2), Event([fifth], BAR // 2)])
    out[-1] = [Event([_fit_pc(0, member.comfortable, low)], BAR)]
    return out


def _chord_voicing(pcs: tuple[int, ...], rng: PitchRange, n: int, target: int) -> list[int]:
    notes: list[int] = []
    for i in range(n):
        pc = pcs[(i + 1) % len(pcs)] if n < len(pcs) else pcs[i % len(pcs)]
        t = target + 4 * i
        p = _fit_pc(pc, rng, t)
        if p not in notes:
            notes.append(p)
    return sorted(notes)


def _harmony(member: ResolvedMember, voices: int, pattern: str) -> list[list[Event]]:
    rng = member.comfortable
    center = (rng.min + rng.max) // 2
    out = []
    for _, pcs in PROGRESSION:
        chord = _chord_voicing(pcs, rng, voices, center - 2 * (voices - 1))
        if pattern == "arpeggio":
            seq = [chord[i % len(chord)] for i in (0, 1, 2, 1, 0, 1, 2, 1)] if len(chord) > 1 else chord * 8
            out.append([Event([p], BAR // 8) for p in seq])
        elif pattern == "rhythmic":
            out.append([Event(chord, BAR // 4) for _ in range(4)])
        else:
            out.append([Event(chord, BAR)])
    return out


def _counter(member: ResolvedMember) -> list[list[Event]]:
    rng = member.comfortable
    center = (rng.min + rng.max) // 2
    out = []
    for _, pcs in PROGRESSION:
        a = _fit_pc(pcs[1], rng, center)
        b = _fit_pc(pcs[2], rng, a + 2)
        out.append([Event([a], BAR // 2), Event([b], BAR // 2)])
    return out


def _lines_for(member: ResolvedMember) -> list[Staff]:
    role = member.role
    center = (member.comfortable.min + member.comfortable.max) // 2
    if member.instrument_id == "piano":
        rh_rng = PitchRange(min=max(60, member.comfortable.min), max=min(84, member.comfortable.max))
        lh_rng = PitchRange(min=max(36, member.comfortable.min), max=min(59, member.comfortable.max))
        rh = _harmony(member.model_copy(update={"comfortable": rh_rng}), min(3, member.max_simultaneous), "rhythmic")
        lh = _bass(member.model_copy(update={"comfortable": lh_rng}))
        return [Staff("treble", rh), Staff("bass", lh)]
    voices = max(1, min(member.max_simultaneous, 2))
    if role == "melody" or role == "doubling":
        m = _melody(member)
    elif role == "bass":
        m = _bass(member)
    elif role == "countermelody" or role == "fill":
        m = _counter(member)
    elif role == "arpeggio":
        m = _harmony(member, 3, "arpeggio")
    elif role == "harmony_rhythmic":
        m = _harmony(member, voices, "rhythmic")
    else:
        m = _harmony(member, voices if role == "harmony_pad" else 1, "pad")
    return [Staff(_clef_for(member, center), m)]


def build_mock_score(ensemble: list[ResolvedMember], title: str) -> Score:
    parts = []
    for i, member in enumerate(ensemble):
        parts.append(
            Part(
                id=f"P{i + 1}",
                name=member.label,
                abbrev=member.label[:4] + ".",
                instrument_id=member.instrument_id,
                role=member.role,
                midi_program=member.midi_program,
                staves=_lines_for(member),
            )
        )
    return Score(
        title=f"[MOCK] {title}",
        subtitle=MOCK_NOTICE,
        tempo_bpm=120,
        beats=4,
        beat_type=4,
        key_fifths=0,
        parts=parts,
    )
