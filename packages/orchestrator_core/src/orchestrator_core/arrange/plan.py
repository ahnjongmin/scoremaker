"""ArrangementPlan — the strategy layer's output contract (docs/MUSICAL_IR_SCHEMA.md §5).

The plan says *what* each part does per section (role, texture pattern, octave preference, counterline, dynamics);
the algorithmic layer turns it into notes. The producer is recorded in ``plan_source``: with D-006 (no Claude API)
plans come from the rule-based strategy (``"rules"``). A future approved LLM provider must emit this same schema;
values outside the enums are rejected and replaced by the rule strategy's values.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PlanRole = Literal["melody", "countermelody", "bass", "harmony_pad", "harmony_rhythmic", "arpeggio", "inner_voice",
                   "doubling", "fill", "rest"]  # fmt: skip
Pattern = Literal[
    "original",  # play the source layer's own rhythm (preservation)
    "sustain",  # held chord tones, one per chord
    "half_notes",
    "repeated_quarters",
    "repeated_eighths",
    "offbeat_comp",  # jazz-light / pop syncopated comp
    "arpeggio_up",
    "alberti",
    "broken_wide",  # romantic piano LH
    "strum_quarters",
    "strum_ballad",
    "root_whole",
    "root_half",
    "root_fifth",
    "root_eighths",
    "walking",
    "guide_tones",  # countermelody: 3rds/7ths, moving at chord changes
    "counterline",  # countermelody: generated line filling melody gaps
    "octave_double",
]
Dynamics = Literal["pp", "p", "mp", "mf", "f", "ff"]


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Assignment(_P):
    part_id: str  # member index as string ("0", "1", ...) or member_id
    role: PlanRole
    pattern: Pattern = "original"
    octave_pref: int = Field(default=0, ge=-2, le=2)
    staff_roles: list[PlanRole] | None = None  # keyboard: [right hand, left hand]


class SectionPlan(_P):
    section_index: int
    label: str
    intent: str
    dynamics: Dynamics = "mf"
    assignments: list[Assignment]
    counterline: bool = False
    reharmonize: bool = False


class TargetKey(_P):
    tonic: str
    mode: Literal["major", "minor"]


class GlobalPlan(_P):
    target_key: TargetKey
    transpose_semitones: int = Field(default=0, ge=-11, le=11)
    style: str
    texture_density: float = Field(ge=0, le=1)
    melody_backups: list[str] = []  # part ids, used when the melody part rests (user rest constraints)


class ArrangementPlan(_P):
    plan_version: Literal["1.0"] = "1.0"
    variant: str = "default"
    global_: GlobalPlan = Field(alias="global")
    sections: list[SectionPlan]
    constraints_applied: list[str] = []
    rationale: list[str] = []  # human-readable reasons for the main decisions

    model_config = ConfigDict(extra="forbid", populate_by_name=True)
