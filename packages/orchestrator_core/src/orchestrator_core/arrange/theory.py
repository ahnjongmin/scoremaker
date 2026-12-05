"""Small, dependency-free music theory helpers for the arrangement engine."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
QUALITIES: dict[str, tuple[int, ...]] = {
    "maj": (0, 4, 7),
    "min": (0, 3, 7),
    "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "min7": (0, 3, 7, 10),
    "dim": (0, 3, 6),
}
MAJOR_SCALE = (0, 2, 4, 5, 7, 9, 11)
MINOR_SCALE = (0, 2, 3, 5, 7, 8, 10)  # natural minor; harmonic 7th handled via chord tones
MAJOR_FIFTHS = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 1: -5, 8: -4, 3: -3, 10: -2, 5: -1}


def parse_pc(name: str) -> int:
    name = name.strip()
    pc = PC[name[0].upper()]
    for ch in name[1:]:
        if ch in "#♯":
            pc += 1
        elif ch in "b♭":
            pc -= 1
    return pc % 12


def parse_chord_label(label: str) -> tuple[int | None, str]:
    """'G:min' / 'C:maj7' / 'D:7' / 'N' -> (root pc, quality). Unknown qualities fall back to maj/min."""
    if not label or label in ("N", "X"):
        return None, "maj"
    root, _, q = label.partition(":")
    q = (q or "maj").split("/")[0]
    if q not in QUALITIES:
        q = "min" if q.startswith("min") else ("dim" if q.startswith(("dim", "hdim")) else "maj")
    return parse_pc(root), q


def chord_tones(root: int, quality: str) -> dict[int, str]:
    """pitch class -> function (root / 3rd / 5th / 7th)."""
    names = ("root", "3rd", "5th", "7th")
    return {(root + iv) % 12: names[i] for i, iv in enumerate(QUALITIES.get(quality, QUALITIES["maj"]))}


def scale_pcs(tonic: int, mode: str) -> set[int]:
    return {(tonic + iv) % 12 for iv in (MINOR_SCALE if mode == "minor" else MAJOR_SCALE)}


def key_fifths(tonic: int, mode: str) -> int:
    rel = (tonic + 3) % 12 if mode == "minor" else tonic
    return MAJOR_FIFTHS[rel]


def key_name(tonic: int, mode: str) -> str:
    f = key_fifths(tonic, mode)
    names_sharp = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    names_flat = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
    return f"{(names_flat if f < 0 else names_sharp)[tonic]} {mode}"


_STEPS = ["C", "D", "E", "F", "G", "A", "B"]
_SHARP_SPELL = [("C", 0), ("C", 1), ("D", 0), ("D", 1), ("E", 0), ("F", 0), ("F", 1), ("G", 0), ("G", 1), ("A", 0),
                ("A", 1), ("B", 0)]  # fmt: skip
_FLAT_SPELL = [("C", 0), ("D", -1), ("D", 0), ("E", -1), ("E", 0), ("F", 0), ("G", -1), ("G", 0), ("A", -1), ("A", 0),
               ("B", -1), ("B", 0)]  # fmt: skip


def spell(midi: int, fifths: int) -> tuple[str, int, int]:
    """MIDI -> (step, alter, octave) using the key signature's accidental direction."""
    pc = midi % 12
    step, alter = (_FLAT_SPELL if fifths < 0 else _SHARP_SPELL)[pc]
    # keys with many sharps/flats: E#/B# and Cb/Fb spellings
    if fifths >= 6 and pc == 5:
        step, alter = "E", 1
    if fifths >= 7 and pc == 0:
        step, alter = "B", 1
    if fifths <= -6 and pc == 11:
        step, alter = "C", -1
    if fifths <= -7 and pc == 4:
        step, alter = "F", -1
    octave = (midi - alter) // 12 - 1
    return step, alter, octave


def estimate_chords(
    notes: Iterable[tuple[int, int, int]], span_ticks: int, total_ticks: int, bass_weight: float = 1.5
) -> list[tuple[int, int, int | None, str, float]]:
    """Template chord estimation on symbolic notes (pitch, start, end) per ``span_ticks`` window.

    Used when the source has no chord track (e.g. chorales). Returns merged (start, end, root, quality, score).
    """
    windows: dict[int, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    lowest: dict[int, tuple[int, int]] = {}
    for p, s, e in notes:
        w0, w1 = s // span_ticks, max(s, e - 1) // span_ticks
        for w in range(w0, w1 + 1):
            a, b = max(s, w * span_ticks), min(e, (w + 1) * span_ticks)
            if b > a:
                windows[w][p % 12] += (b - a) / span_ticks
                if w not in lowest or p < lowest[w][0]:
                    lowest[w] = (p, b - a)
    out: list[tuple[int, int, int | None, str, float]] = []
    for w in range((total_ticks + span_ticks - 1) // span_ticks):
        hist = windows.get(w)
        if not hist:
            out.append((w * span_ticks, (w + 1) * span_ticks, None, "maj", 0.0))
            continue
        tot = sum(hist.values()) or 1.0
        bass_pc = lowest[w][0] % 12 if w in lowest else None
        best: tuple[int | None, str, float] = (None, "maj", -1e9)
        for root in range(12):
            for q in ("maj", "min", "7", "dim"):
                tones = {(root + iv) % 12 for iv in QUALITIES[q]}
                sc = sum(v for pc, v in hist.items() if pc in tones) - sum(
                    v for pc, v in hist.items() if pc not in tones
                )
                sc /= tot
                if bass_pc == root:
                    sc += 0.15 * bass_weight
                sc -= {"7": 0.08, "dim": 0.06}.get(q, 0.0)
                if sc > best[2]:
                    best = (root, q, sc)
        out.append((w * span_ticks, (w + 1) * span_ticks, best[0], best[1], round(best[2], 3)))
    merged: list[tuple[int, int, int | None, str, float]] = []
    for c in out:
        if merged and merged[-1][2] == c[2] and merged[-1][3] == c[3]:
            m = merged[-1]
            merged[-1] = (m[0], c[1], m[2], m[3], max(m[4], c[4]))
        else:
            merged.append(c)
    return merged


def chord_label(root: int | None, quality: str, fifths: int = 0) -> str:
    if root is None:
        return "N"
    step, alter, _ = spell(60 + root, fifths)
    return f"{step}{'#' if alter > 0 else ('b' if alter < 0 else '')}:{quality}"
