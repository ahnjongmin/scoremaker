"""Pipeline contracts. Every pipeline declares its execution_mode; mock results are never presented as real."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from orchestrator_core.instruments.models import ResolvedMember

ExecutionMode = Literal["production", "mock", "fallback"]


class MockNotAllowedError(RuntimeError):
    """Raised when a mock pipeline is requested in a production environment."""


class PipelineCancelled(RuntimeError):
    pass


@dataclass(frozen=True)
class StepSpec:
    key: str
    weight: float  # relative share of total progress


@dataclass(frozen=True)
class PipelineContext:
    input_kind: Literal["audio", "midi", "musicxml"]
    input_sha256: str
    input_duration_s: float | None
    ensemble: list[ResolvedMember]
    settings: dict[str, Any]
    project_title: str
    seed: int = 0
    analysis_ir_json: str | None = None  # Phase 3: the analysis IR the arrangement is built from
    member_ids: tuple[str, ...] = ()
    member_roles_explicit: tuple[bool, ...] = ()  # the user picked the role (vs. instrument default)


@dataclass(frozen=True)
class Artifact:
    kind: Literal["musicxml", "midi", "analysis_json", "pdf", "audio", "ir"]
    filename: str
    media_type: str
    content: bytes


@dataclass
class PipelineResult:
    execution_mode: ExecutionMode
    pipeline_name: str
    pipeline_version: str
    summary: dict[str, Any]
    artifacts: list[Artifact] = field(default_factory=list)


class ProgressReporter(Protocol):
    def step_started(self, key: str) -> None: ...
    def step_finished(self, key: str, metrics: dict[str, Any] | None = None) -> None: ...
    def is_cancelled(self) -> bool: ...


class Pipeline(Protocol):
    name: str
    version: str
    execution_mode: ExecutionMode
    steps: tuple[StepSpec, ...]

    def run(self, ctx: PipelineContext, reporter: ProgressReporter) -> PipelineResult: ...
