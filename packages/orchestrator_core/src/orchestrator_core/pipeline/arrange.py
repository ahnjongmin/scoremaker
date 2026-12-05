"""Production arrangement pipeline (Phase 3): analysis IR -> arranged score for the user's ensemble.

Real computation, no placeholder data. The strategy layer is rule-based (``plan_source="rules"``, D-006: no
LLM API). Musical quality is checked with automatic rules and metrics only — it is not certified by listening.
"""

from __future__ import annotations

import json
from typing import Any

from orchestrator_core.arrange import ENGINE_NAME, ENGINE_VERSION, ArrangementResult, ArrangeSettings
from orchestrator_core.arrange.constraints import apply_constraints, build_spec
from orchestrator_core.arrange.optimize import evaluate, select
from orchestrator_core.arrange.plan import ArrangementPlan
from orchestrator_core.arrange.quantize import from_analysis_ir
from orchestrator_core.arrange.score import ArrangedScore, SourceScore
from orchestrator_core.arrange.strategy import RuleStrategy
from orchestrator_core.arrange.theory import chord_label, key_fifths, key_name
from orchestrator_core.arrange.to_ir import to_ir
from orchestrator_core.export.arranged import to_midi, to_musicxml
from orchestrator_core.ir.models import IRDocument

from .base import (
    Artifact,
    ExecutionMode,
    PipelineCancelled,
    PipelineContext,
    PipelineResult,
    ProgressReporter,
    StepSpec,
)

NOTICE = (
    "규칙 기반 전략(plan_source=rules)과 알고리즘으로 생성한 편곡입니다. 음역·동시음·리듬 난이도 규칙과 "
    "원곡 대비 지표로 자동 검증했지만, 실제 연주·청취로 음악적 품질을 검증한 결과는 아닙니다."
)


class NoAnalysisError(ValueError):
    pass


def check_plan_override(plan: dict[str, Any], src: SourceScore, n_members: int) -> str | None:
    """Return a reason when a user-edited plan no longer fits the source/ensemble (then rules are used)."""
    try:
        p = ArrangementPlan.model_validate(plan)
    except Exception as e:  # noqa: BLE001 - surfaced to the user as text
        return f"invalid plan: {str(e)[:200]}"
    if len(p.sections) != len(src.sections):
        return "section count changed"
    for sp in p.sections:
        ids = sorted(int(a.part_id) for a in sp.assignments)
        if ids != list(range(n_members)):
            return "ensemble changed"
        if sum(1 for a in sp.assignments if a.role == "melody" or (a.staff_roles and "melody" in a.staff_roles)) != 1:
            return f"section {sp.section_index + 1}: exactly one melody part required"
    return None


def notes_view(score: ArrangedScore, limit: int = 6000) -> dict[str, Any]:
    """Compact before/after data for the UI piano roll (ticks; 12 ticks = 1 beat)."""
    src = score.source
    t = score.transpose
    return {
        "ticks_per_beat": 12,
        "beats_per_bar": src.beats_per_bar,
        "bpm": score.tempo_bpm or src.bpm,
        "n_measures": src.n_measures,
        "transpose": t,
        "original": {
            k: [[n.start, n.dur, n.pitch + t] for n in getattr(src, k)][:limit] for k in ("melody", "bass", "harmony")
        },
        "arranged": [
            {
                "label": p.label,
                "instrument_id": p.instrument_id,
                "notes": [[n.start, n.dur, n.pitch, n.layer, n.op] for n in p.notes][:limit],
            }
            for p in score.parts
        ],
        "sections": [
            {"label": s.label, "start_measure": s.start_measure + 1, "end_measure": s.end_measure + 1}
            for s in src.sections
        ],
        "chords": [
            {
                "start": c.start,
                "end": c.end,
                "label": chord_label(
                    None if c.root is None else (c.root + t) % 12, c.quality, key_fifths(src.key_tonic, src.key_mode)
                ),
            }
            for c in src.chords
        ][:2000],
    }


class ArrangementPipeline:
    name = "arrangement-pipeline"
    version = ENGINE_VERSION
    execution_mode: ExecutionMode = "production"
    steps: tuple[StepSpec, ...] = (
        StepSpec("load_analysis", 0.1),
        StepSpec("plan", 0.1),
        StepSpec("arrange", 0.5),
        StepSpec("validate", 0.1),
        StepSpec("export", 0.2),
    )

    def run(self, ctx: PipelineContext, reporter: ProgressReporter) -> PipelineResult:
        def step(key: str) -> None:
            if reporter.is_cancelled():
                raise PipelineCancelled()
            reporter.step_started(key)

        step("load_analysis")
        if not ctx.analysis_ir_json:
            raise NoAnalysisError("no analysis IR in the pipeline context")
        doc = IRDocument.model_validate_json(ctx.analysis_ir_json)
        src = from_analysis_ir(doc, title=ctx.project_title)
        reporter.step_finished(
            "load_analysis",
            {
                "execution_mode": "production",
                "adapter": "arrange.quantize",
                "measures": src.n_measures,
                "melody_notes": len(src.melody),
                "bass_notes": len(src.bass),
                "harmony_notes": len(src.harmony),
                "dropped": src.notes_dropped,
            },
        )

        step("plan")
        st = ArrangeSettings.from_dict(ctx.settings)
        specs = [
            build_spec(
                i,
                m,
                ctx.member_ids[i] if i < len(ctx.member_ids) else None,
                role_explicit=ctx.member_roles_explicit[i] if i < len(ctx.member_roles_explicit) else False,
            )
            for i, m in enumerate(ctx.ensemble)
        ]
        applied = apply_constraints(specs, st.constraints)
        strat = RuleStrategy()
        plan_source: str = strat.plan_source
        override_note = None
        if st.plan_override:
            override_note = check_plan_override(st.plan_override, src, len(specs))
        if st.plan_override and override_note is None:
            plans = [ArrangementPlan.model_validate(st.plan_override)]
            plans[0].variant = "user_edited"
            plan_source = "rules+user"
        else:
            plans = strat.plans(src, specs, st, 3)
            if override_note:
                applied.append(f"plan_override_ignored:{override_note}")
        for p in plans:
            p.constraints_applied = applied
        reporter.step_finished(
            "plan",
            {
                "execution_mode": "production",
                "adapter": f"strategy.{strat.name}",
                "plan_source": plan_source,
                "candidates": len(plans),
            },
        )

        step("arrange")
        cands = []
        for p in plans:
            if reporter.is_cancelled():
                raise PipelineCancelled()
            cands.append(evaluate(p, src, specs, st))
        best = select(cands)
        res = ArrangementResult(best, cands, st, specs, plan_source, strat.name, applied)
        reporter.step_finished(
            "arrange",
            {
                "execution_mode": "production",
                "adapter": f"{ENGINE_NAME}",
                "variant": best.plan.variant,
                "objective": best.objective,
            },
        )

        step("validate")
        rep = best.report.to_json(limit=300)
        reporter.step_finished(
            "validate",
            {"execution_mode": "production", "adapter": "arrange.validate", **{k: v for k, v in rep["counts"].items()}},
        )

        step("export")
        title = ctx.project_title or "Arrangement"
        sub = f"AI Orchestrator · {st.mode} · {st.style} (rules)"
        xml = to_musicxml(best.score, specs, best.plan, title=title, subtitle=sub)
        mid = to_midi(best.score, specs, title=title)
        arr_ir = to_ir(
            res,
            pipeline_version=self.version,
            input_sha256=ctx.input_sha256,
            settings_snapshot=ctx.settings,
            seed=ctx.seed,
        )
        summary = self._summary(ctx, src, res, override_note)
        report = {**summary, "changes": [c.__dict__ for c in best.score.changes], "notes_view": notes_view(best.score)}
        arts = [
            Artifact("musicxml", "arrangement.musicxml", "application/vnd.recordare.musicxml+xml", xml.encode()),
            Artifact("midi", "arrangement.mid", "audio/midi", mid),
            Artifact("ir", "arrangement.ir.json", "application/json", arr_ir.model_dump_json(by_alias=True).encode()),
            Artifact(
                "analysis_json",
                "arrangement-report.json",
                "application/json",
                json.dumps(report, ensure_ascii=False).encode(),
            ),
        ]
        reporter.step_finished(
            "export", {"execution_mode": "production", "adapter": "export.arranged", "artifacts": len(arts)}
        )
        return PipelineResult("production", self.name, self.version, summary, arts)

    @staticmethod
    def _summary(
        ctx: PipelineContext, src: SourceScore, res: ArrangementResult, override_note: str | None
    ) -> dict[str, Any]:
        s = res.summary()
        best = res.best
        acts: dict[str, dict[str, int]] = {}
        for c in best.score.changes:
            acts.setdefault(c.layer, {})
            acts[c.layer][c.action] = acts[c.layer].get(c.action, 0) + 1
        return {
            "execution_mode": "production",
            "is_test_data": False,
            "notice": NOTICE,
            "input": {"kind": ctx.input_kind, "duration_s": ctx.input_duration_s, "sha256": ctx.input_sha256},
            "analysis": {
                "bpm": src.bpm,
                "time_signature": f"{src.beats_per_bar}/{src.beat_unit}",
                "key": key_name(src.key_tonic, src.key_mode),
                "measures": src.n_measures,
                "sections": [
                    {"label": x.label, "measures": [x.start_measure + 1, x.end_measure + 1]} for x in src.sections
                ],
                "source_quality": src.quality,
                "quantize_cleanup": src.notes_dropped,
                "analysis_ir_id": src.source_ir_id,
            },
            "arrangement": {
                "mode": res.settings.mode,
                "style": res.settings.style,
                "fidelity_setting": res.settings.fidelity,
                "difficulty": res.settings.difficulty,
                "plan_source": res.plan_source,
                "strategy": res.strategy,
                "engine": s["engine"],
                "plan_variant": s["plan_variant"],
                "rationale": s["rationale"],
                "key": key_name((src.key_tonic + best.score.transpose) % 12, src.key_mode),
                "transpose_semitones": best.score.transpose,
                "tempo_bpm": best.score.tempo_bpm,
                "measures": src.n_measures,
                "parts": [
                    {
                        "label": p.label,
                        "instrument_id": p.instrument_id,
                        "member_id": p.member_id,
                        "roles_by_section": p.roles_by_section,
                        "notes": len(p.notes),
                        "is_keyboard": res.specs[i].is_keyboard,
                    }
                    for i, p in enumerate(best.score.parts)
                ],
                "plan": best.plan.model_dump(mode="json", by_alias=True),
                "plan_override_ignored": override_note,
                "constraints_applied": res.constraints_applied,
            },
            "objective": {
                "value": s["objective"],
                "terms": s["objective_terms"],
                "weights": s["objective_weights"],
                "candidates": s["candidates"],
            },
            "fidelity": s["fidelity"],
            "compliance": s["compliance"],
            "style": s["style"],
            "validation": {**s["validation"], "issues": s["validation"]["issues"][:60]},
            "changes_summary": acts,
            "quality_verified_by_listening": False,
        }
