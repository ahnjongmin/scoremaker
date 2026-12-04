"""Instrument profile schema (docs/INSTRUMENT_DATABASE.md §3) and member override resolution."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Difficulty = Literal["beginner", "intermediate", "advanced", "professional"]
DIFFICULTY_LEVELS: tuple[Difficulty, ...] = ("beginner", "intermediate", "advanced", "professional")

MusicalRole = Literal[
    "melody",
    "countermelody",
    "bass",
    "harmony_pad",
    "harmony_rhythmic",
    "arpeggio",
    "inner_voice",
    "doubling",
    "fill",
]
MUSICAL_ROLES: tuple[str, ...] = MusicalRole.__args__  # type: ignore[attr-defined]

Midi = int


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PitchRange(_Strict):
    min: Midi = Field(ge=0, le=127)
    max: Midi = Field(ge=0, le=127)

    @model_validator(mode="after")
    def _ordered(self) -> PitchRange:
        if self.min > self.max:
            raise ValueError(f"range min {self.min} > max {self.max}")
        return self

    def contains(self, other: PitchRange) -> bool:
        return self.min <= other.min and other.max <= self.max


class Transposition(_Strict):
    chromatic: int = 0
    diatonic: int = 0
    octave_display: int = 0


class Clefs(_Strict):
    default: Literal["treble", "alto", "tenor", "bass", "grand"]
    allowed: list[Literal["treble", "alto", "tenor", "bass"]]


class Ranges(_Strict):
    absolute: PitchRange
    professional: PitchRange
    comfortable_by_level: dict[Difficulty, PitchRange]
    sweet_spot: PitchRange

    @model_validator(mode="after")
    def _nested(self) -> Ranges:
        if not self.absolute.contains(self.professional):
            raise ValueError("professional range must lie within absolute range")
        for level in DIFFICULTY_LEVELS:
            if level not in self.comfortable_by_level:
                raise ValueError(f"comfortable range missing for level {level}")
            if not self.absolute.contains(self.comfortable_by_level[level]):
                raise ValueError(f"comfortable range for {level} exceeds absolute range")
        return self


class Polyphony(_Strict):
    max_simultaneous: int = Field(ge=1, le=10)
    sustained_max: int = Field(ge=1, le=10)
    by_level: dict[Difficulty, int]

    @model_validator(mode="after")
    def _bounded(self) -> Polyphony:
        if self.sustained_max > self.max_simultaneous:
            raise ValueError("sustained_max > max_simultaneous")
        for level in DIFFICULTY_LEVELS:
            v = self.by_level.get(level)
            if v is None or not 1 <= v <= self.max_simultaneous:
                raise ValueError(f"polyphony.by_level[{level}] invalid")
        return self


class Techniques(_Strict):
    available: list[str]
    by_level: dict[Difficulty, list[str] | Literal["all"]]

    def for_level(self, level: Difficulty) -> list[str]:
        v = self.by_level.get(level, [])
        return list(self.available) if v == "all" else list(v)

    @model_validator(mode="after")
    def _subset(self) -> Techniques:
        avail = set(self.available)
        for level, v in self.by_level.items():
            if v != "all" and not set(v) <= avail:
                raise ValueError(f"techniques for {level} not subset of available: {set(v) - avail}")
        return self


class Idiom(_Strict):
    max_leap_semitones: dict[Difficulty, int]


class Breath(_Strict):
    max_phrase_seconds: dict[Difficulty, float]
    min_breath_gap_beats: float


class Keyboard(_Strict):
    max_notes_per_hand: int
    hand_span_semitones: dict[Difficulty, int]


class Strings(_Strict):
    open: list[Midi]


class Notation(_Strict):
    staves: int = Field(ge=1, le=3)


class InstrumentProfile(_Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    version: int = Field(ge=1)
    family: Literal["strings_bowed", "woodwind", "brass", "keyboard", "percussion", "voice", "plucked"]
    names: dict[str, str]
    abbrev: dict[str, str]
    midi_program: int = Field(ge=1, le=128)
    transposition: Transposition
    clefs: Clefs
    range: Ranges
    polyphony: Polyphony
    techniques: Techniques
    roles_suitable: list[MusicalRole]
    default_role: MusicalRole
    idiom: Idiom
    notation: Notation
    strings: Strings | None = None
    breath: Breath | None = None
    keyboard: Keyboard | None = None

    @model_validator(mode="after")
    def _role(self) -> InstrumentProfile:
        if self.default_role not in self.roles_suitable:
            raise ValueError("default_role must be in roles_suitable")
        if self.strings is not None:
            for p in self.strings.open:
                if not self.range.absolute.min <= p <= self.range.absolute.max:
                    raise ValueError("open string outside absolute range")
        return self

    def written_pitch(self, concert_midi: int) -> int:
        """Written pitch = concert pitch - transposition.chromatic (+ display octave)."""
        return concert_midi - self.transposition.chromatic - 12 * self.transposition.octave_display


class MemberOverrides(_Strict):
    range: PitchRange | None = None
    comfortable: PitchRange | None = None
    max_simultaneous: int | None = Field(default=None, ge=1, le=10)
    techniques_allowed: list[str] | None = None


class MemberConfig(_Strict):
    instrument_id: str
    label: str | None = Field(default=None, max_length=60)
    players: int = Field(default=1, ge=1, le=32)
    difficulty: Difficulty = "intermediate"
    role: MusicalRole | None = None
    overrides: MemberOverrides = MemberOverrides()


class ResolvedMember(_Strict):
    instrument_id: str
    instrument_version: int
    label: str
    players: int
    difficulty: Difficulty
    role: MusicalRole
    range: PitchRange
    comfortable: PitchRange
    max_simultaneous: int
    techniques: list[str]
    transposition: Transposition
    midi_program: int


class OverrideError(ValueError):
    pass


def resolve_member(profile: InstrumentProfile, member: MemberConfig, locale: str = "en") -> ResolvedMember:
    """Apply user overrides on top of profile defaults. Overrides may only narrow the profile."""
    lvl = member.difficulty
    o = member.overrides
    rng = o.range or profile.range.absolute
    if not profile.range.absolute.contains(rng):
        raise OverrideError(
            f"{profile.id}: range {rng.min}-{rng.max} exceeds instrument range "
            f"{profile.range.absolute.min}-{profile.range.absolute.max}"
        )
    comfortable = o.comfortable or profile.range.comfortable_by_level[lvl]
    # clamp default comfortable range into a user-narrowed range
    if o.comfortable is None:
        lo, hi = max(comfortable.min, rng.min), min(comfortable.max, rng.max)
        if lo > hi:
            lo, hi = rng.min, rng.max
        comfortable = PitchRange(min=lo, max=hi)
    if not rng.contains(comfortable):
        raise OverrideError(f"{profile.id}: comfortable range must lie within playable range")
    max_sim = o.max_simultaneous or profile.polyphony.by_level[lvl]
    if max_sim > profile.polyphony.max_simultaneous:
        raise OverrideError(f"{profile.id}: max simultaneous notes {max_sim} > {profile.polyphony.max_simultaneous}")
    techniques = profile.techniques.for_level(lvl)
    if o.techniques_allowed is not None:
        unknown = set(o.techniques_allowed) - set(profile.techniques.available)
        if unknown:
            raise OverrideError(f"{profile.id}: unknown techniques {sorted(unknown)}")
        techniques = [t for t in profile.techniques.available if t in set(o.techniques_allowed)]
    role = member.role or profile.default_role
    if role not in profile.roles_suitable:
        raise OverrideError(f"{profile.id}: role {role} not suitable")
    return ResolvedMember(
        instrument_id=profile.id,
        instrument_version=profile.version,
        label=member.label or profile.names.get(locale, profile.names["en"]),
        players=member.players,
        difficulty=lvl,
        role=role,
        range=rng,
        comfortable=comfortable,
        max_simultaneous=max_sim,
        techniques=techniques,
        transposition=profile.transposition,
        midi_program=profile.midi_program,
    )
