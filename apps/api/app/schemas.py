from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from orchestrator_core.instruments.models import Difficulty, MemberConfig, MusicalRole
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- auth
class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)
    locale: Literal["ko", "en"] = "ko"


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(ORM):
    id: uuid.UUID
    email: str
    display_name: str
    locale: str
    plan: str
    created_at: datetime


class AuthOut(BaseModel):
    user: UserOut
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth token type, not a secret
    expires_at: datetime


# ---------------------------------------------------------------- projects
class ProjectIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("title")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("title must not be blank")
        return v


class ProjectPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class AssetOut(ORM):
    id: uuid.UUID
    project_id: uuid.UUID
    kind: str
    format: str
    original_filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    status: str
    duration_s: float | None
    sample_rate: int | None
    channels: int | None
    created_at: datetime


class StepOut(ORM):
    key: str
    position: int
    weight: float
    status: str
    execution_mode: str | None
    metrics: dict[str, Any]
    started_at: datetime | None
    finished_at: datetime | None


class ArtifactOut(ORM):
    id: uuid.UUID
    kind: str
    filename: str
    media_type: str
    size_bytes: int
    execution_mode: str
    created_at: datetime


class JobOut(ORM):
    id: uuid.UUID
    project_id: uuid.UUID
    arrangement_id: uuid.UUID | None
    asset_id: uuid.UUID | None
    type: str
    status: str
    progress: float
    execution_mode: str
    pipeline_name: str
    pipeline_version: str
    error_code: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    steps: list[StepOut]


class JobDetailOut(JobOut):
    result: dict[str, Any] | None
    artifacts: list[ArtifactOut]
    settings_snapshot: dict[str, Any]


class ProjectProgress(BaseModel):
    has_source: bool
    has_ensemble: bool
    has_settings: bool
    latest_job_status: str | None
    has_analysis: bool = False
    latest_analysis_status: str | None = None


class ProjectOut(ORM):
    id: uuid.UUID
    title: str
    description: str | None
    created_at: datetime
    updated_at: datetime
    progress: ProjectProgress
    latest_job: JobOut | None = None  # latest arrangement (pipeline) job
    latest_analysis: JobOut | None = None  # latest audio analysis job
    source: AssetOut | None = None
    ensemble_size: int = 0


class ProjectList(BaseModel):
    items: list[ProjectOut]
    total: int


# ---------------------------------------------------------------- instruments / ensemble
class InstrumentOut(BaseModel):
    id: str
    version: int
    family: str
    profile: dict[str, Any]
    written_range: dict[str, int]  # notated range (differs from profile.range for transposing instruments)
    monophonic: bool


class EnsembleIn(BaseModel):
    members: list[MemberConfig] = Field(min_length=1, max_length=24)


class EnsembleMemberOut(BaseModel):
    id: uuid.UUID
    position: int
    config: dict[str, Any]
    resolved: dict[str, Any]


class EnsembleOut(BaseModel):
    project_id: uuid.UUID
    members: list[EnsembleMemberOut]


# ---------------------------------------------------------------- arrangement settings
_KEY_RE = re.compile(r"^[A-G](#|b)? (major|minor)$")
Style = Literal["classical_chamber", "romantic", "baroque", "pop_ballad", "film", "minimal", "jazz_light"]


class KeySetting(BaseModel):
    preserve: bool = True
    target: str | None = None

    @field_validator("target")
    @classmethod
    def _key(cls, v: str | None) -> str | None:
        if v is not None and not _KEY_RE.match(v):
            raise ValueError("key must look like 'D major' or 'F# minor'")
        return v


class TempoSetting(BaseModel):
    preserve: bool = True
    target_bpm: float | None = Field(default=None, ge=30, le=300)


class RoleLock(BaseModel):
    type: Literal["role_lock"]
    member_id: uuid.UUID
    role: MusicalRole


class RestConstraint(BaseModel):
    type: Literal["rest"]
    member_id: uuid.UUID
    measures: tuple[int, int]

    @field_validator("measures")
    @classmethod
    def _range(cls, v: tuple[int, int]) -> tuple[int, int]:
        if v[0] < 1 or v[1] < v[0]:
            raise ValueError("measures must be [start, end] with 1 <= start <= end")
        return v


class TechniqueForbid(BaseModel):
    type: Literal["technique_forbid"]
    member_id: uuid.UUID
    technique: str = Field(min_length=1, max_length=40)


Constraint = Annotated[RoleLock | RestConstraint | TechniqueForbid, Field(discriminator="type")]


class ArrangementSettings(BaseModel):
    """docs/API_SPEC.md §3.4 (D-006: no LLM / natural-language constraints)."""

    model_config = ConfigDict(extra="forbid")
    mode: Literal["preservation", "preservation_skeleton", "rearrangement"] = "rearrangement"
    style: Style = "classical_chamber"
    difficulty: Difficulty = "intermediate"
    fidelity: int = Field(default=70, ge=0, le=100)
    key: KeySetting = KeySetting()
    tempo: TempoSetting = TempoSetting()
    constraints: list[Constraint] = Field(default_factory=list, max_length=100)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    # Phase 3: a user-edited ArrangementPlan (roles/patterns per section) to re-run with; validated on save
    plan_override: dict[str, Any] | None = None

    @field_validator("plan_override")
    @classmethod
    def _plan(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        if v is not None:
            from orchestrator_core.arrange.plan import ArrangementPlan

            ArrangementPlan.model_validate(v)
        return v


class ArrangementIn(BaseModel):
    name: str = Field(default="Arrangement", min_length=1, max_length=120)
    settings: ArrangementSettings = ArrangementSettings()


class ArrangementOut(ORM):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    settings: dict[str, Any]
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------- analysis (Phase 2)
InputClassHint = Literal["vocal_with_accomp", "instrumental_with_accomp", "small_ensemble", "solo_piano"]


class AnalysisIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    separate: bool = True
    compare_models: bool = False
    input_class_hint: InputClassHint | None = None
