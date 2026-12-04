"""MOCK pipeline (Phase 1, TEMPORARY).

It performs NO audio analysis. It walks through the same steps as the planned real pipeline,
then emits a fixed placeholder score (I-vi-IV-V in C major) voiced for the user's ensemble so that
the upload -> configure -> process -> result flow can be exercised end to end.
Every output is labelled MOCK / TEST DATA.
"""

from __future__ import annotations

import json
import time
from typing import Any

from orchestrator_core.export.midi import score_to_midi
from orchestrator_core.export.musicxml import score_to_musicxml
from orchestrator_core.mock_score import MOCK_NOTICE, build_mock_score

from .base import (
    Artifact,
    ExecutionMode,
    PipelineCancelled,
    PipelineContext,
    PipelineResult,
    ProgressReporter,
    StepSpec,
)

MOCK_STEPS: tuple[StepSpec, ...] = (
    StepSpec("preprocess", 0.05),
    StepSpec("separate", 0.20),
    StepSpec("beats", 0.10),
    StepSpec("key_chord", 0.10),
    StepSpec("transcribe", 0.20),
    StepSpec("arrange", 0.15),
    StepSpec("validate", 0.10),
    StepSpec("export", 0.10),
)


class MockPipeline:
    name = "mock-pipeline"
    version = "0.1.0"
    execution_mode: ExecutionMode = "mock"
    steps = MOCK_STEPS

    def __init__(self, step_delay_s: float = 0.0) -> None:
        self._delay = step_delay_s

    def run(self, ctx: PipelineContext, reporter: ProgressReporter) -> PipelineResult:
        artifacts: list[Artifact] = []
        score = None
        for step in self.steps:
            if reporter.is_cancelled():
                raise PipelineCancelled()
            reporter.step_started(step.key)
            if self._delay:
                time.sleep(self._delay)
            metrics: dict[str, Any] = {"execution_mode": "mock", "adapter": f"mock.{step.key}"}
            if step.key == "arrange":
                score = build_mock_score(ctx.ensemble, title=ctx.project_title)
                metrics["parts"] = len(score.parts)
            elif step.key == "export":
                assert score is not None
                artifacts.append(
                    Artifact(
                        "musicxml",
                        "mock-score.musicxml",
                        "application/vnd.recordare.musicxml+xml",
                        score_to_musicxml(score).encode("utf-8"),
                    )
                )
                artifacts.append(Artifact("midi", "mock-score.mid", "audio/midi", score_to_midi(score)))
            reporter.step_finished(step.key, metrics)

        summary = self._summary(ctx, score)
        artifacts.append(
            Artifact(
                "analysis_json",
                "mock-analysis.json",
                "application/json",
                json.dumps(summary, ensure_ascii=False, indent=2).encode("utf-8"),
            )
        )
        return PipelineResult(
            execution_mode="mock",
            pipeline_name=self.name,
            pipeline_version=self.version,
            summary=summary,
            artifacts=artifacts,
        )

    @staticmethod
    def _summary(ctx: PipelineContext, score: Any) -> dict[str, Any]:
        return {
            "execution_mode": "mock",
            "is_test_data": True,
            "notice": MOCK_NOTICE,
            "input": {"kind": ctx.input_kind, "duration_s": ctx.input_duration_s, "sha256": ctx.input_sha256},
            "analysis": {
                "bpm": 120,
                "time_signature": "4/4",
                "key": "C major",
                "chords": ["C", "Am", "F", "G", "C", "Am", "G", "C"],
                "sections": [{"label": "A (mock)", "measures": [1, 8]}],
                "input_class": None,
            },
            "arrangement": {
                "mode": ctx.settings.get("mode"),
                "style": ctx.settings.get("style"),
                "plan_source": "mock",
                "parts": [{"label": p.name, "instrument_id": p.instrument_id, "role": p.role} for p in score.parts]
                if score
                else [],
                "measures": 8,
            },
            "validation": {"errors": 0, "warnings": 0, "note": "mock — no validation rules executed"},
        }
