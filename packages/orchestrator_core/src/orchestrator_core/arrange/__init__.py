"""Phase 3 arrangement engine (Musical IR -> arranged score for the user's ensemble).

Layers: quantize (IR -> SourceScore) -> strategy (plan: roles/style/counterline/reharm; rules, D-006) ->
engine (notes: octave DP, joint voicing Viterbi, textures, countermelody) -> validate (+auto-fix) ->
metrics (fidelity, compliance) -> optimize (K plans, weighted objective) -> to_ir / export.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .constraints import MemberSpec, apply_constraints
from .optimize import Candidate, evaluate, select, weights
from .plan import ArrangementPlan
from .score import ArrangedScore, SourceScore
from .strategy import ArrangeSettings, RuleStrategy, StrategyProvider

ENGINE_NAME = "arrange-engine"
ENGINE_VERSION = "0.3.0"


@dataclass
class ArrangementResult:
    best: Candidate
    candidates: list[Candidate]
    settings: ArrangeSettings
    specs: list[MemberSpec]
    plan_source: str
    strategy: str
    constraints_applied: list[str]

    @property
    def score(self) -> ArrangedScore:
        return self.best.score

    @property
    def plan(self) -> ArrangementPlan:
        return self.best.plan

    def summary(self) -> dict[str, Any]:
        b = self.best
        return {
            "engine": f"{ENGINE_NAME} {ENGINE_VERSION}",
            "mode": self.settings.mode,
            "plan_source": self.plan_source,
            "strategy": self.strategy,
            "plan_variant": b.plan.variant,
            "objective": b.objective,
            "objective_terms": b.terms,
            "objective_weights": weights(self.settings),
            "candidates": [
                {"variant": c.plan.variant, "objective": c.objective, "terms": c.terms} for c in self.candidates
            ],  # fmt: skip
            "fidelity": b.fidelity,
            "compliance": b.compliance,
            "style": b.style,
            "validation": b.report.to_json(),
            "rationale": b.plan.rationale,
            "constraints_applied": self.constraints_applied,
            "transpose_semitones": b.score.transpose,
            "tempo_bpm": b.score.tempo_bpm,
        }


def arrange(src: SourceScore, specs: list[MemberSpec], settings: ArrangeSettings,
            strategy: StrategyProvider | None = None, k: int = 3) -> ArrangementResult:  # fmt: skip
    if not specs:
        raise ValueError("ensemble is empty")
    applied = apply_constraints(specs, settings.constraints)
    strat = strategy or RuleStrategy()
    if settings.plan_override:
        plans = [ArrangementPlan.model_validate(settings.plan_override)]
        plans[0].variant = "user_edited"
        source = "rules+user" if strat.plan_source == "rules" else f"{strat.plan_source}+user"
    else:
        plans = strat.plans(src, specs, settings, k)
        source = strat.plan_source
    for p in plans:
        p.constraints_applied = applied
    cands = [evaluate(p, src, specs, settings) for p in plans]
    best = select(cands)
    return ArrangementResult(best, cands, settings, specs, source, getattr(strat, "name", "unknown"), applied)


__all__ = ["ArrangeSettings", "ArrangementResult", "MemberSpec", "SourceScore", "arrange"]
