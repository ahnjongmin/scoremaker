"""Objective function + candidate selection.

Two levels of optimisation:
1. inside the realiser, dynamic programming chooses octaves (per phrase), voicings (Viterbi over slices) and
   countermelody pitches;
2. here, K candidate plans from the strategy layer are realised, validated/auto-fixed and scored with a weighted
   objective; the best one is returned and all scores are kept for transparency.

Objective terms (each 0..1, higher is better): similarity to the original, range fit, playability, voice leading,
role fit, musical completeness. Weights depend on the mode, the fidelity setting and the difficulty.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .constraints import MemberSpec
from .engine import realize
from .metrics import compliance, fidelity, style_profile
from .plan import ArrangementPlan
from .score import ArrangedScore
from .strategy import ArrangeSettings
from .validate import ValidationReport, validate


def weights(st: ArrangeSettings) -> dict[str, float]:
    if st.is_preservation:
        w = {"similarity": 0.35, "range_fit": 0.15, "playability": 0.15, "voice_leading": 0.1, "role_fit": 0.1,
             "completeness": 0.15}  # fmt: skip
    else:
        f = st.fidelity / 100
        w = {"similarity": 0.1 + 0.25 * f, "range_fit": 0.15, "playability": 0.15, "voice_leading": 0.15,
             "role_fit": 0.15, "completeness": 0.15}  # fmt: skip
    if st.difficulty == "beginner":
        w["playability"] += 0.1
    tot = sum(w.values())
    return {k: round(v / tot, 4) for k, v in w.items()}


def terms(score: ArrangedScore, specs: list[MemberSpec], st: ArrangeSettings, fid: dict[str, Any],
          rep: ValidationReport) -> dict[str, float]:  # fmt: skip
    notes = [(n, i) for i, p in enumerate(score.parts) for n in p.notes]
    n_tot = max(1, len(notes))
    # similarity
    mp = fid["melody_pitch_preservation"] or 0.0
    ct = fid["melody_contour_similarity"] or 0.0
    hp = fid["harmony_preservation"] or 0.0
    rs = fid["rhythm_similarity"] or 0.0
    nr = fid["note_retention"] or 0.0
    sim = (0.4 * mp + 0.15 * ct + 0.25 * hp + 0.1 * rs + 0.1 * nr) if st.is_preservation else \
        (0.5 * mp + 0.2 * ct + 0.3 * hp)  # fmt: skip
    # range fit
    comfort = sum(1 for n, i in notes if specs[i].comfort_lo <= n.pitch <= specs[i].comfort_hi) / n_tot
    outside = sum(1 for n, i in notes if not specs[i].lo <= n.pitch <= specs[i].hi) / n_tot
    range_fit = max(0.0, comfort - 5 * outside)
    # playability: unresolved problems per note
    err = sum(1 for x in rep.issues if x.severity == "error" and not x.auto_fixed)
    warn = sum(1 for x in rep.issues if x.severity == "warning" and not x.auto_fixed)
    play = max(0.0, 1 - (3 * err + warn) / n_tot * 4)
    # voice leading: average melodic interval inside accompaniment lines + crossings above the melody
    moves: list[int] = []
    for p in score.parts:
        for staff in {n.staff for n in p.notes}:
            line = sorted((n for n in p.notes if n.staff == staff and n.layer in ("harmony", "counter")),
                          key=lambda n: (n.start, -n.pitch))  # fmt: skip
            tops: dict[int, int] = {}
            for n in line:
                tops.setdefault(n.start, n.pitch)
            seq = [tops[t] for t in sorted(tops)]
            moves += [abs(b - a) for a, b in zip(seq, seq[1:], strict=False)]
    avg = sum(moves) / len(moves) if moves else 0.0
    cross = next((int(x.message.split()[-1].rstrip("회")) for x in rep.issues if x.rule == "VOICE_CROSSING"), 0)
    vl = math.exp(-avg / 7) - min(0.4, cross / n_tot * 2)
    # role fit: suitability of every (part, section) role + melody on top of the texture
    fits = []
    for s in specs:
        for r in score.parts[s.index].roles_by_section:
            if r == "rest":
                continue
            ok = 1.0 if r in s.roles_suitable or r == "bass" and s.is_keyboard else 0.3
            if s.locked_role and r != s.locked_role:
                ok = 0.0
            if s.role_explicit and s.preferred_role != r and r != "melody":
                ok *= 0.8
            fits.append(ok)
    role_fit = (sum(fits) / len(fits) if fits else 0.0) - min(0.3, cross / n_tot)
    # completeness: melody present, bass present, chord thirds present, no empty measures that had music
    mt = score.source.measure_ticks
    src_m = {n.start // mt for n in score.source.all_notes()}
    arr_m = {n.start // mt for n, _ in notes} | {
        m for n, _ in notes for m in range(n.start // mt, (n.end - 1) // mt + 1)
    }
    cover = len(src_m & arr_m) / len(src_m) if src_m else 1.0
    has_bass = any(n.layer == "bass" for n, _ in notes) or not score.source.bass
    compl = 0.4 * cover + 0.3 * mp + 0.15 * hp + 0.15 * (1.0 if has_bass else 0.0)
    return {k: round(max(0.0, min(1.0, v)), 4) for k, v in {
        "similarity": sim, "range_fit": range_fit, "playability": play, "voice_leading": vl, "role_fit": role_fit,
        "completeness": compl}.items()}  # fmt: skip


@dataclass
class Candidate:
    plan: ArrangementPlan
    score: ArrangedScore
    report: ValidationReport
    fidelity: dict[str, Any]
    terms: dict[str, float]
    objective: float
    compliance: dict[str, Any] = field(default_factory=dict)
    style: dict[str, Any] = field(default_factory=dict)


def evaluate(plan: ArrangementPlan, src: Any, specs: list[MemberSpec], st: ArrangeSettings) -> Candidate:
    score = realize(src, specs, st, plan)
    rep = validate(score, specs, fix=True)
    fid = fidelity(score)
    t = terms(score, specs, st, fid, rep)
    w = weights(st)
    obj = round(sum(w[k] * t[k] for k in w), 4)
    roles = {s.index: score.parts[s.index].roles_by_section for s in specs}
    return Candidate(plan, score, rep, fid, t, obj, compliance(score, specs, rep, roles), style_profile(score))


def select(cands: list[Candidate]) -> Candidate:
    return max(cands, key=lambda c: (c.objective, c.plan.variant == "default"))
