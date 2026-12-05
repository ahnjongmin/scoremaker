"""Metrics (mir_eval). Note metrics follow MIREX conventions: onset ±50 ms, pitch within 50 cents."""

from __future__ import annotations

from typing import Any

import numpy as np
from orchestrator_core.audio.transcription.base import NoteEvent
from orchestrator_core.audio.transcription.compare import note_metrics


def gt_notes(tracks: dict[str, list], roles: list[str] | None = None) -> list[NoteEvent]:
    out = []
    for role, notes in tracks.items():
        if roles is None or role in roles:
            out += [NoteEvent(int(p), float(on), float(off), int(v), 1.0) for p, on, off, v in notes]
    return sorted(out, key=lambda n: n.onset_s)


def notes(ref: list[NoteEvent], est: list[NoteEvent]) -> dict[str, float]:
    m = note_metrics(ref, est)
    m["f1_with_offset"] = note_metrics(ref, est, with_offset=True)["f1"]
    # chroma-tolerant F1: pitch class correct, octave ignored (diagnoses octave errors)
    fold = lambda ns: [NoteEvent(60 + n.pitch % 12, n.onset_s, n.offset_s, n.velocity, n.confidence) for n in ns]  # noqa: E731
    m["f1_octave_folded"] = note_metrics(fold(ref), fold(est))["f1"]
    return m


def chords(
    ref: list[tuple[float, float, str]], est: list[tuple[float, float, str]], duration: float
) -> dict[str, float]:
    import mir_eval

    if not ref or not est:
        return {}
    ri = np.array([[a, b] for a, b, _ in ref])
    rl = [c for _, _, c in ref]
    ei = np.array([[a, b] for a, b, _ in est])
    el = [c for _, _, c in est]
    ei, el = mir_eval.util.adjust_intervals(
        ei, el, ri.min(), ri.max(), mir_eval.chord.NO_CHORD, mir_eval.chord.NO_CHORD
    )
    iv, rl2, el2 = mir_eval.util.merge_labeled_intervals(ri, rl, ei, el)
    dur = mir_eval.util.intervals_to_durations(iv)
    out = {}
    for name, fn in (("root", mir_eval.chord.root), ("majmin", mir_eval.chord.majmin),
                     ("sevenths", mir_eval.chord.sevenths), ("mirex", mir_eval.chord.mirex)):  # fmt: skip
        comp = fn(rl2, el2)
        out[name] = round(float(mir_eval.chord.weighted_accuracy(comp, dur)), 4)
    return out


def key(ref: str, est: str) -> dict[str, float]:
    import mir_eval

    if not ref or not est:
        return {}
    norm = lambda s: s.replace("Db", "C#").replace("Gb", "F#").replace("Ab", "G#")  # noqa: E731
    return {
        "weighted": float(mir_eval.key.weighted_score(norm(ref), norm(est))),
        "exact": float(norm(ref) == norm(est)),
    }


def tempo(ref: float, est: float) -> dict[str, float]:
    if not ref:
        return {}
    acc1 = abs(est - ref) / ref <= 0.04
    acc2 = any(abs(est * f - ref) / ref <= 0.04 for f in (1, 2, 0.5, 3, 1 / 3))
    return {"acc1": float(acc1), "acc2": float(acc2), "est": est, "ref": ref}


def beats(ref: list[float], est: list[float], ref_down: list[float], est_down: list[float]) -> dict[str, float]:
    import mir_eval

    if not ref:
        return {}
    r = mir_eval.beat.trim_beats(np.array(ref))
    e = mir_eval.beat.trim_beats(np.array(est)) if est else np.array([])
    out = {"beat_f": round(float(mir_eval.beat.f_measure(r, e)), 4)}
    if ref_down:
        rd = mir_eval.beat.trim_beats(np.array(ref_down))
        ed = mir_eval.beat.trim_beats(np.array(est_down)) if est_down else np.array([])
        out["downbeat_f"] = round(float(mir_eval.beat.f_measure(rd, ed, f_measure_threshold=0.07)), 4)
    return out


def sections(ref: list[tuple[float, float, str]], est: list[dict[str, Any]]) -> dict[str, float]:
    import mir_eval

    if not ref or not est:
        return {}
    ri = np.array([[a, b] for a, b, _ in ref])
    ei = np.array([[s["start_s"], s["end_s"]] for s in est])
    ei[-1, 1] = max(ei[-1, 1], ri[-1, 1])
    ei[0, 0] = 0.0
    p, r, f = mir_eval.segment.detection(ri, ei, window=3.0, trim=True)
    rl = [lbl for _, _, lbl in ref]
    el = [s["label"] for s in est]
    ei2, el2 = mir_eval.util.adjust_intervals(ei, el, 0.0, float(ri[-1, 1]))
    pp, pr, pf = mir_eval.segment.pairwise(ri, rl, ei2, el2)
    return {"boundary_f@3s": round(float(f), 4), "boundary_p": round(float(p), 4), "boundary_r": round(float(r), 4),
            "pairwise_f": round(float(pf), 4), "est_sections": len(est), "ref_sections": len(ref)}  # fmt: skip
