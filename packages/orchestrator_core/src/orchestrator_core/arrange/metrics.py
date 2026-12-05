"""Comparison of the arranged score with the original (docs/MUSICAL_IR_SCHEMA.md §6) + user-condition compliance.

These metrics are computed on symbolic data; they say how much of the *source representation* survived and
whether constraints were respected. They are not a measure of musical beauty — that still needs listening tests.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from .constraints import MemberSpec
from .score import GRID, TPB, ArrangedScore
from .theory import QUALITIES
from .validate import ValidationReport

KEPT_ACTIONS = {"kept", "octave_shifted", "moved", "split", "simplified", "merged", "revoiced", "auto_fixed"}


def _family(q: str) -> str:
    return "min" if q in ("min", "min7") else ("dim" if q == "dim" else "maj")


def _contour(pitches: list[int]) -> list[int]:
    return [(b > a) - (b < a) for a, b in zip(pitches, pitches[1:], strict=False)]


def _lev(a: list[int], b: list[int]) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def _chord_of(notes: list[tuple[int, int, int]], a: int, b: int) -> tuple[int | None, str]:
    hist: dict[int, float] = defaultdict(float)
    low: tuple[int, int] | None = None
    for p, s, e in notes:
        x, y = max(s, a), min(e, b)
        if y > x:
            hist[p % 12] += y - x
            if low is None or p < low[0]:
                low = (p, y - x)
    if not hist:
        return None, "maj"
    tot = sum(hist.values())
    best: tuple[int | None, str, float] = (None, "maj", -1e9)
    for r in range(12):
        for q in ("maj", "min", "dim", "7", "min7"):
            tones = {(r + iv) % 12 for iv in QUALITIES[q]}
            sc = sum(v for pc, v in hist.items() if pc in tones) - sum(v for pc, v in hist.items() if pc not in tones)
            sc = sc / tot + (0.2 if low and low[0] % 12 == r else 0.0) - (0.05 if q in ("dim", "7", "min7") else 0.0)
            if sc > best[2]:
                best = (r, q, sc)
    return best[0], best[1]


def fidelity(score: ArrangedScore) -> dict[str, Any]:
    src, t = score.source, score.transpose
    all_notes = [n for p in score.parts for n in p.notes]
    mel_arr = sorted((n for n in all_notes if n.layer in ("melody",)), key=lambda n: n.start)
    mel_idx: dict[int, set[int]] = defaultdict(set)
    for n in mel_arr:
        for k in range(n.start - GRID, n.start + GRID + 1):
            mel_idx[k].add(n.pitch % 12)
    hit = sum(1 for n in src.melody if (n.pitch + t) % 12 in mel_idx.get(n.start, set()))
    mel_pres = hit / len(src.melody) if src.melody else None
    c_src, c_arr = _contour([n.pitch for n in src.melody]), _contour([n.pitch for n in mel_arr])
    contour = 1 - _lev(c_src, c_arr) / max(1, len(c_src), len(c_arr)) if c_src else None
    # harmony: estimate the chord of the arranged notes inside every source chord span
    tri = [(n.pitch, n.start, n.end) for n in all_notes]
    agree = tot = 0
    for c in src.chords:
        if c.root is None:
            continue
        d = c.end - c.start
        r, q = _chord_of(tri, c.start, c.end)
        tot += d
        if r == (c.root + t) % 12 and _family(q) == _family(c.quality):
            agree += d
    harm = agree / tot if tot else None
    # rhythm: onset-set Jaccard per measure
    mt = src.measure_ticks
    s_on: dict[int, set[int]] = defaultdict(set)
    a_on: dict[int, set[int]] = defaultdict(set)
    for sn in src.all_notes():
        s_on[sn.start // mt].add(sn.start)
    for n in all_notes:
        a_on[n.start // mt].add(n.start)
    js = [len(s_on[m] & a_on[m]) / len(s_on[m] | a_on[m]) for m in set(s_on) | set(a_on) if s_on[m] | a_on[m]]
    rhythm = sum(js) / len(js) if js else None
    # retention from the change history (one entry per source note; the last decision wins)
    last: dict[str, str] = {}
    for ch in score.changes:
        if ch.source_id:
            last[ch.source_id] = ch.action
    ids = [n.id for n in src.all_notes()]
    acts = Counter(last.get(i, "unlogged") for i in ids)
    retained = sum(v for k, v in acts.items() if k in KEPT_ACTIONS)
    by_layer: dict[str, dict[str, int]] = {}
    for layer, notes in (("melody", src.melody), ("bass", src.bass), ("harmony", src.harmony)):
        by_layer[layer] = dict(Counter(last.get(n.id, "unlogged") for n in notes))
    return {
        "melody_pitch_preservation": _r(mel_pres),
        "melody_contour_similarity": _r(contour),
        "harmony_preservation": _r(harm),
        "rhythm_similarity": _r(rhythm),
        "structure_preservation": 1.0,  # measures and sections are carried over 1:1 by construction
        "note_retention": _r(retained / len(ids)) if ids else None,
        "note_actions": dict(acts),
        "note_actions_by_layer": by_layer,
    }


def compliance(score: ArrangedScore, specs: list[MemberSpec], report: ValidationReport,
               plan_roles: dict[int, list[str]]) -> dict[str, Any]:  # fmt: skip
    tot = abs_ok = com_ok = dur_ok = 0
    per_part = []
    for s in specs:
        notes = score.parts[s.index].notes
        a = sum(1 for n in notes if s.lo <= n.pitch <= s.hi)
        c = sum(1 for n in notes if s.comfort_lo <= n.pitch <= s.comfort_hi)
        d = sum(1 for n in notes if n.dur >= s.min_dur)
        tot += len(notes)
        abs_ok, com_ok, dur_ok = abs_ok + a, com_ok + c, dur_ok + d
        roles = plan_roles.get(s.index, [])
        per_part.append({
            "label": s.label, "instrument_id": s.instrument_id, "difficulty": s.difficulty, "notes": len(notes),
            "in_range": _r(a / len(notes)) if notes else None, "in_comfort": _r(c / len(notes)) if notes else None,
            "min_duration_ok": _r(d / len(notes)) if notes else None,
            "roles": dict(Counter(roles)), "pitch_span": [min((n.pitch for n in notes), default=None),
                                                          max((n.pitch for n in notes), default=None)],
        })  # fmt: skip
    locked = [s for s in specs if s.locked_role]
    lock_ok = sum(1 for s in locked if all(r == s.locked_role or r == "rest" for r in plan_roles.get(s.index, [])))
    explicit = [s for s in specs if s.role_explicit and not s.locked_role]
    expl_ok = sum(1 for s in explicit if s.preferred_role in plan_roles.get(s.index, []))
    rest_viol = sum(1 for i in report.issues if i.rule == "REST_CONSTRAINT")
    unresolved = [i for i in report.issues if not i.auto_fixed and i.severity == "error"]
    return {
        "range_absolute": _r(abs_ok / tot) if tot else None,
        "range_comfortable": _r(com_ok / tot) if tot else None,
        "min_note_value": _r(dur_ok / tot) if tot else None,
        "unresolved_errors": len(unresolved),
        "role_locks_honoured": f"{lock_ok}/{len(locked)}",
        "explicit_roles_honoured": f"{expl_ok}/{len(explicit)}",
        "rest_constraint_violations": rest_viol,
        "parts": per_part,
    }


def style_profile(score: ArrangedScore) -> dict[str, Any]:
    gens = Counter(n.generator or n.op for p in score.parts for n in p.notes)
    tot = sum(gens.values()) or 1
    generated = sum(v for k, v in gens.items() if k and ("." in k or k.startswith("generated")))
    beats = score.source.total_ticks / TPB
    return {
        "generators": dict(gens.most_common(20)),
        "generated_share": _r(generated / tot),
        "notes_per_beat": _r(tot / max(1.0, beats)),
    }


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 4)
