"""Model-vs-model and model-vs-reference note comparison (mir_eval conventions)."""

from __future__ import annotations

from typing import Any

from .base import NoteEvent, Transcription


def note_metrics(ref: list[NoteEvent], est: list[NoteEvent], onset_tolerance: float = 0.05,
                 with_offset: bool = False) -> dict[str, float]:  # fmt: skip
    """Note-level precision/recall/F1 (pitch within 50 cents + onset within ±50 ms; optionally offsets).

    Also returns onset-only F1 (pitch ignored) and pitch accuracy among onset-matched notes.
    """
    import mir_eval
    import numpy as np

    def arr(ns: list[NoteEvent]) -> tuple[Any, Any]:
        if not ns:
            return np.zeros((0, 2)), np.zeros(0)
        iv = np.array([[n.onset_s, max(n.offset_s, n.onset_s + 1e-3)] for n in ns])
        hz = np.array([440.0 * 2 ** ((n.pitch - 69) / 12) for n in ns])
        return iv, hz

    ri, rp = arr(ref)
    ei, ep = arr(est)
    if len(ri) == 0 or len(ei) == 0:
        z = {"precision": 0.0, "recall": 0.0, "f1": 0.0, "onset_f1": 0.0, "pitch_accuracy": 0.0}
        return z | {"ref_notes": len(ref), "est_notes": len(est)}
    p, r, f, _ = mir_eval.transcription.precision_recall_f1_overlap(
        ri, rp, ei, ep, onset_tolerance=onset_tolerance, offset_ratio=0.2 if with_offset else None
    )
    op, orr, of = mir_eval.transcription.onset_precision_recall_f1(ri, ei, onset_tolerance=onset_tolerance)
    # pitch accuracy: of the reference notes whose onset was found, the share also found with the right pitch
    # (pitch-constrained optimal matching vs onset-only optimal matching; valid for polyphony too)
    pa = min(1.0, float(r) / float(orr)) if orr > 0 else 0.0
    return {"precision": round(float(p), 4), "recall": round(float(r), 4), "f1": round(float(f), 4),
            "onset_precision": round(float(op), 4), "onset_recall": round(float(orr), 4),
            "onset_f1": round(float(of), 4), "pitch_accuracy": round(pa, 4),
            "ref_notes": len(ref), "est_notes": len(est)}  # fmt: skip


def agreement_matrix(results: list[Transcription]) -> dict[str, dict[str, float]]:
    """Symmetric F1 agreement between models that ran on the same source (no ground truth needed)."""
    out: dict[str, dict[str, float]] = {}
    for a in results:
        key_a = f"{a.model}@{a.stem}"
        out[key_a] = {}
        for b in results:
            key_b = f"{b.model}@{b.stem}"
            out[key_a][key_b] = 1.0 if a is b else note_metrics(a.notes, b.notes)["f1"]
    return out
