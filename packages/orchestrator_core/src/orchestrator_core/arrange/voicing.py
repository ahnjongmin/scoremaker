"""Joint harmony voicing: assigns concrete pitches to every harmony voice of the ensemble, slice by slice.

Per slice, candidate joint voicings are built with a beam search over voices (range cost, ordering, melody
clearance, spacing, chord-tone coverage priority 3rd/7th > root > 5th). Across slices a Viterbi pass minimises
static cost + voice-leading cost (movement, parallel perfect intervals, common-tone retention).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import combinations

LINE_CANDS = 7
BLOCK_CANDS = 8
VOICE_BEAM = 60
SLICE_CANDS = 36


@dataclass
class HVoice:
    """A harmony voice: a single line (cap 1) or a block (keyboard hand / guitar / divisi, cap >= 2)."""

    key: tuple[int, int]  # (part index, staff)
    lo: int
    hi: int
    cap: int
    center: float
    range_cost: Callable[[int], float]
    span: int = 12  # max block span (hand span for keyboards)
    anchor: str | None = None  # "below_melody" (RH under a melody in the same hand) | "above_bass" (LH over bass)


@dataclass
class Slice:
    start: int
    end: int
    pcs: list[int]  # required pitch classes, priority order
    weights: dict[int, float]  # pc -> missing penalty
    melody: int | None  # sounding melody pitch at slice start (concert, after transposition)
    bass: int | None  # sounding bass pitch
    anchors: dict[tuple[int, int], int]  # voice key -> anchor pitch for this slice (melody/bass in the same part)
    third: int | None = None
    from_src: bool = False  # slice comes from the source harmony (vs. the chord track)
    onset_pcs: set[int] = field(default_factory=set)  # pitch classes attacked at this slice in the source
    src_dur: int = 0  # longest source note starting here


def _line_cands(v: HVoice, sl: Slice) -> list[tuple[int, float]]:
    lo, hi = v.lo, v.hi
    a = sl.anchors.get(v.key)
    if a is not None and v.anchor == "below_melody":
        lo, hi = max(lo, a - v.span + 1), min(hi, a - 1)
    elif a is not None and v.anchor == "above_bass":
        lo, hi = max(lo, a + 3), min(hi, a + v.span - 1)
    out = []
    for p in range(lo, hi + 1):
        if p % 12 in sl.weights:
            out.append((p, v.range_cost(p) * 0.6 + abs(p - v.center) * 0.02))
    out.sort(key=lambda x: x[1])
    return out[:LINE_CANDS]


def _block_cands(v: HVoice, sl: Slice) -> list[tuple[tuple[int, ...], float]]:
    lo, hi = v.lo, v.hi
    a = sl.anchors.get(v.key)
    span = v.span
    if a is not None and v.anchor == "below_melody":
        lo, hi = max(lo, a - span + 1), min(hi, a - 1)
    elif a is not None and v.anchor == "above_bass":
        lo, hi = max(lo, a + 3), min(hi, a + span - 1)
    if hi < lo:
        return []
    cap = min(v.cap, len(sl.pcs)) if sl.pcs else 0
    out: list[tuple[tuple[int, ...], float]] = []
    pcs = sl.pcs[: max(cap, 3)]
    for n in range(cap, 0, -1):
        for chosen in combinations(pcs, n):
            for base in range(lo, min(hi, lo + 12) + 1):
                if base % 12 != chosen[0] and base % 12 not in chosen:
                    continue
                # close position upwards from base
                notes = [base]
                rest = [pc for pc in chosen if pc != base % 12]
                ok = True
                for pc in rest:
                    p = notes[-1] + 1
                    while p % 12 != pc:
                        p += 1
                    notes.append(p)
                notes.sort()
                if notes[-1] > hi or notes[-1] - notes[0] > span:
                    ok = False
                if not ok:
                    continue
                cost = sum(v.range_cost(p) for p in notes) * 0.3 + abs(sum(notes) / len(notes) - v.center) * 0.03
                cost += (cap - n) * 1.2  # fewer notes than the hand can play
                out.append((tuple(notes), cost))
        if len(out) >= BLOCK_CANDS * 2:
            break
    # also shift each block up by octaves inside the range
    more: list[tuple[tuple[int, ...], float]] = []
    for blk, c in out:
        for k in (12, 24):
            sh = tuple(p + k for p in blk)
            if sh[-1] <= hi:
                more.append(
                    (
                        sh,
                        c
                        + sum(v.range_cost(p) for p in sh) * 0.3
                        - sum(v.range_cost(p) for p in blk) * 0.3
                        + abs(sum(sh) / len(sh) - v.center) * 0.03
                        - abs(sum(blk) / len(blk) - v.center) * 0.03,
                    )
                )
    out = sorted(set(out + more), key=lambda x: x[1])
    return out[:BLOCK_CANDS]


def _flat(j: tuple[tuple[int, ...], ...]) -> list[int]:
    return [p for blk in j for p in blk]


def slice_candidates(voices: list[HVoice], sl: Slice) -> list[tuple[tuple[tuple[int, ...], ...], float]]:
    """Beam over voices (ordered high -> low). Each voice contributes a tuple of pitches (empty = rest)."""
    beam: list[tuple[tuple[tuple[int, ...], ...], float]] = [((), 0.0)]
    for vi, v in enumerate(voices):
        opts: list[tuple[tuple[int, ...], float]]
        if v.cap <= 1:
            opts = [((p,), c) for p, c in _line_cands(v, sl)]
        else:
            opts = list(_block_cands(v, sl))
        opts.append(((), 6.0))  # resting is allowed but expensive
        nxt: list[tuple[tuple[tuple[int, ...], ...], float]] = []
        for partial, pc_cost in beam:
            prev_low = min((p for blk in partial for p in blk), default=None)
            for o, oc in opts:
                c = pc_cost + oc
                if o and prev_low is not None:
                    top = max(o)
                    if top > prev_low:  # voice crossing with the voice above
                        c += 1.5 + 0.2 * (top - prev_low)
                    elif top == prev_low:
                        c += 0.8
                    elif prev_low - top > 12 and vi > 0 and voices[vi - 1].cap <= 1 and v.cap <= 1:
                        c += 0.4  # wide gap between upper voices
                if o and sl.melody is not None:
                    for p in o:
                        if p > sl.melody:
                            c += 2.5 + 0.1 * (p - sl.melody)
                        elif p == sl.melody:
                            c += 1.2
                if o and sl.bass is not None:
                    for p in o:
                        if p < sl.bass:
                            c += 1.5
                nxt.append((partial + (o,), c))
        nxt.sort(key=lambda x: x[1])
        beam = nxt[:VOICE_BEAM]
    out = []
    for j, c in beam:
        flat = _flat(j)
        present = (
            {p % 12 for p in flat}
            | ({sl.bass % 12} if sl.bass is not None else set())
            | ({sl.melody % 12} if sl.melody is not None else set())
        )
        miss = sum(w for pc, w in sl.weights.items() if pc not in present)
        if sl.third is not None:
            dbl = sum(1 for p in flat if p % 12 == sl.third)
            miss += 0.5 * max(0, dbl - 1)
        out.append((j, c + miss))
    out.sort(key=lambda x: x[1])
    return out[:SLICE_CANDS]


def _transition(a: tuple[tuple[int, ...], ...], b: tuple[tuple[int, ...], ...]) -> float:
    cost = 0.0
    lines_a, lines_b = [], []
    for x, y in zip(a, b, strict=True):
        if not x or not y:
            cost += 0.3 if (x or y) else 0.0
            continue
        if len(x) == 1 and len(y) == 1:
            d = abs(x[0] - y[0])
            cost += 0.12 * d + (0.6 if d > 7 else 0.0) - (0.15 if d == 0 else 0.0)
            lines_a.append(x[0])
            lines_b.append(y[0])
        else:
            cost += 0.06 * sum(min(abs(p - q) for q in y) for p in x)
            cost += 0.02 * abs(sum(x) / len(x) - sum(y) / len(y))
    for i in range(len(lines_a)):
        for k in range(i + 1, len(lines_a)):
            ia = abs(lines_a[i] - lines_a[k]) % 12
            ib = abs(lines_b[i] - lines_b[k]) % 12
            if ia == ib and ia in (0, 7) and lines_a[i] != lines_b[i]:
                cost += 0.8  # parallel unisons/octaves/fifths
    return cost


def voice_slices(voices: list[HVoice], slices: list[Slice]) -> list[tuple[tuple[int, ...], ...]]:
    """Viterbi over slices; returns, per slice, one pitch tuple per voice (same order as ``voices``)."""
    if not voices or not slices:
        return [tuple(() for _ in voices) for _ in slices]
    cands = [slice_candidates(voices, s) or [(tuple(() for _ in voices), 50.0)] for s in slices]
    cost = [c for _, c in cands[0]]
    back: list[list[int]] = [[-1] * len(cands[0])]
    for t in range(1, len(slices)):
        prev = cands[t - 1]
        cur = cands[t]
        new_cost, ptr = [], []
        for cj, sj in cur:
            best, bi = 1e18, 0
            for i, (ci, _) in enumerate(prev):
                v = cost[i] + _transition(ci, cj)
                if v < best:
                    best, bi = v, i
            new_cost.append(best + sj)
            ptr.append(bi)
        cost = new_cost
        back.append(ptr)
    j = min(range(len(cost)), key=lambda x: cost[x])
    path = [0] * len(slices)
    for t in range(len(slices) - 1, -1, -1):
        path[t] = j
        j = back[t][j]
    return [cands[t][path[t]][0] for t in range(len(slices))]
