"""Analysis IR (performance time, seconds) -> beat-quantised ``SourceScore``.

The IR beat grid is the time base: a note's onset is converted to a fractional beat by interpolating between the
detected beats (so rubato and tempo drift do not smear the grid), then snapped to a 16th-note grid. Melody and
bass are made strictly monophonic; harmony keeps its polyphony with duplicate pitches merged.

``from_ground_truth`` builds the same structure from the evaluation datasets' ground-truth annotations (an
"oracle" source) so the arrangement engine can be evaluated separately from transcription errors.
"""

from __future__ import annotations

import bisect
import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from orchestrator_core.ir.models import IRDocument

from .score import GRID, TPB, ChordSpan, SectionSpan, SNote, SourceScore
from .theory import chord_label, estimate_chords, key_fifths, parse_chord_label, parse_pc

SECTION_FUNCS = {"intro", "verse", "prechorus", "chorus", "bridge", "interlude", "outro"}


@dataclass
class RawNote:
    pitch: int
    on: float
    off: float
    vel: int = 80
    id: str = ""
    conf: float = 1.0


class BeatMap:
    """Seconds <-> ticks through a (possibly uneven) beat grid, with a measure-aligned origin."""

    def __init__(self, beat_times: Sequence[float], downbeat_index: int, beats_per_bar: int, bpm: float) -> None:
        bt = sorted(beat_times)
        if len(bt) < 2:
            step = 60.0 / bpm
            bt = [i * step for i in range(max(2, len(bt) + 2))]
            downbeat_index = 0
        self.bt = bt
        d = sorted(b - a for a, b in zip(bt, bt[1:], strict=False))
        self.step = d[len(d) // 2] if d else 60.0 / bpm
        # tick 0 = start of the measure containing the first detected beat (pickup measure padded with rests)
        self.origin_beat = downbeat_index - beats_per_bar * math.ceil(downbeat_index / beats_per_bar)
        self.phase = 0.0  # ticks subtracted after mapping (systematic onset latency vs. the beat grid)

    def beat_pos(self, t: float) -> float:
        bt = self.bt
        if t <= bt[0]:
            return (t - bt[0]) / self.step
        if t >= bt[-1]:
            return len(bt) - 1 + (t - bt[-1]) / self.step
        i = bisect.bisect_right(bt, t) - 1
        return i + (t - bt[i]) / max(bt[i + 1] - bt[i], 1e-6)

    def tick(self, t: float) -> float:
        return (self.beat_pos(t) - self.origin_beat) * TPB - self.phase

    def seconds(self, tick: float) -> float:
        """Inverse of ``tick`` (used to compare arranged notes with audio-time ground truth)."""
        bp = (tick + self.phase) / TPB + self.origin_beat
        bt = self.bt
        if bp <= 0:
            return bt[0] + bp * self.step
        if bp >= len(bt) - 1:
            return bt[-1] + (bp - (len(bt) - 1)) * self.step
        i = int(bp)
        return bt[i] + (bp - i) * (bt[i + 1] - bt[i])

    def estimate_phase(self, onsets: Sequence[float]) -> float:
        """Systematic onset offset (ticks) vs. the beat grid, via circular statistics on the 16th-note circle.

        A transcriber's latency of ~half a 16th makes plain rounding flip notes between grid slots; the circular
        mean finds the offset, and the beat-circle concentration decides between the 16th-periodic candidates.
        Applied only when onsets are clearly concentrated (resultant length > 0.5).
        """
        ticks = [self.tick(t) for t in onsets]
        if len(ticks) < 16:
            return 0.0

        def resultant(period: float, shift: float) -> tuple[float, float]:
            c = sum(math.cos(2 * math.pi * (x - shift) / period) for x in ticks) / len(ticks)
            s = sum(math.sin(2 * math.pi * (x - shift) / period) for x in ticks) / len(ticks)
            return math.hypot(c, s), math.atan2(s, c) * period / (2 * math.pi)

        r16, m16 = resultant(GRID, 0.0)
        if r16 < 0.5:
            return 0.0
        cands = [m16 + k * GRID for k in (-1, 0, 1)]
        best = max(cands, key=lambda c: (round(resultant(TPB, c)[0], 3), -abs(c)))
        return best if abs(best) >= 0.5 else 0.0


def _snap(x: float, grid: int) -> int:
    return int(round(x / grid)) * grid


def _quantize(raw: list[RawNote], bm: BeatMap, dropped: dict[str, int], layer: str) -> list[SNote]:
    out: list[SNote] = []
    for r in raw:
        s, e = _snap(bm.tick(r.on), GRID), _snap(bm.tick(r.off), GRID)
        if e <= 0:
            dropped[f"{layer}_before_start"] = dropped.get(f"{layer}_before_start", 0) + 1
            continue
        s = max(0, s)
        if e <= s:
            e = s + GRID
        out.append(SNote(pitch=r.pitch, start=s, dur=e - s, vel=r.vel, src=(r.id,) if r.id else (), conf=r.conf))
    return out


def monophonize(notes: list[SNote], keep: Literal["highest", "lowest"], dropped: dict[str, int], layer: str,
                legato_gap: int = GRID) -> list[SNote]:  # fmt: skip
    """One note at a time: at equal onsets keep the highest/lowest, truncate overlaps, close tiny gaps."""
    sign = -1 if keep == "highest" else 1
    notes = sorted(notes, key=lambda n: (n.start, sign * n.pitch))
    out: list[SNote] = []
    for n in notes:
        if out and out[-1].start == n.start:
            out[-1].src = out[-1].src + n.src  # the absorbed note is merged, not silently lost
            dropped[f"{layer}_simultaneous_merged"] = dropped.get(f"{layer}_simultaneous_merged", 0) + 1
            continue
        if out and out[-1].end > n.start:
            out[-1].dur = n.start - out[-1].start
        out.append(n)
    for a, b in zip(out, out[1:], strict=False):
        gap = b.start - a.end
        if 0 < gap <= legato_gap and (a.dur >= 2 * GRID or legato_gap > GRID):
            a.dur += gap
    return out


def absorb_glides(notes: list[SNote], dropped: dict[str, int], layer: str) -> list[SNote]:
    """Merge 16th-or-shorter fragments that are pitch-glide artefacts (±1 semitone, touching a neighbour)."""
    out = list(notes)
    changed = True
    while changed:
        changed = False
        for i, n in enumerate(out):
            if n.dur > GRID:
                continue
            nxt = out[i + 1] if i + 1 < len(out) else None
            prv = out[i - 1] if i > 0 else None
            if nxt and nxt.start == n.end and abs(nxt.pitch - n.pitch) <= 1 and nxt.dur > n.dur:
                nxt.dur += nxt.start - n.start
                nxt.start = n.start
                nxt.src = n.src + nxt.src
            elif prv and prv.end == n.start and abs(prv.pitch - n.pitch) <= 1 and prv.dur > n.dur:
                prv.dur += n.dur
                prv.src = prv.src + n.src
            else:
                continue
            del out[i]
            dropped[f"{layer}_glide_merged"] = dropped.get(f"{layer}_glide_merged", 0) + 1
            changed = True
            break
    return out


def fix_octave_outliers(notes: list[SNote], dropped: dict[str, int], layer: str, window: int = 9) -> list[SNote]:
    """Transcription octave errors: a note > 9 semitones from its local median is moved by octaves toward it."""
    ps = [n.pitch for n in notes]
    for i, n in enumerate(notes):
        lo, hi = max(0, i - window // 2), min(len(ps), i + window // 2 + 1)
        med = sorted(ps[lo:hi])[(hi - lo) // 2]
        moved = False
        while n.pitch - med > 9:
            n.pitch -= 12
            moved = True
        while med - n.pitch > 9:
            n.pitch += 12
            moved = True
        if moved:
            dropped[f"{layer}_octave_corrected"] = dropped.get(f"{layer}_octave_corrected", 0) + 1
    return notes


def readable_grid(notes: list[SNote], dropped: dict[str, int], layer: str) -> list[SNote]:
    """If most onsets already sit on 8th notes, snap the remaining 16th-grid onsets (transcription jitter)."""
    if len(notes) < 8:
        return notes
    eighth = TPB // 2
    share = sum(1 for n in notes if n.start % eighth == 0) / len(notes)
    if share < 0.6:
        return notes
    out: list[SNote] = []
    for n in notes:
        if n.start % eighth:
            end = n.end
            n.start = int(round(n.start / eighth)) * eighth
            n.dur = max(eighth, end - n.start)
            dropped[f"{layer}_snapped_8th"] = dropped.get(f"{layer}_snapped_8th", 0) + 1
        if out and out[-1].start == n.start:
            out[-1].src = out[-1].src + n.src
            dropped[f"{layer}_simultaneous_merged"] = dropped.get(f"{layer}_simultaneous_merged", 0) + 1
            continue
        if out and out[-1].end > n.start:
            out[-1].dur = n.start - out[-1].start
        out.append(n)
    for a, b in zip(out, out[1:], strict=False):  # 16th stubs followed by a rest -> an 8th
        if a.dur < eighth and a.start % eighth == 0 and b.start - a.start >= eighth:
            a.dur = eighth
    return out


def merge_duplicates(notes: list[SNote]) -> list[SNote]:
    notes = sorted(notes, key=lambda n: (n.pitch, n.start))
    out: list[SNote] = []
    for n in notes:
        if out and out[-1].pitch == n.pitch and out[-1].end > n.start:  # overlap (touching = re-attack)
            last = out[-1]
            last.dur = max(last.end, n.end) - last.start
            last.src = last.src + n.src
            continue
        out.append(n)
    return sorted(out, key=lambda n: (n.start, n.pitch))


def build_source_score(
    *,
    title: str,
    beat_times: Sequence[float],
    downbeat_index: int,
    beats_per_bar: int,
    beat_unit: int,
    bpm: float,
    duration_s: float,
    melody: list[RawNote],
    bass: list[RawNote],
    harmony: list[RawNote],
    chords: list[tuple[float, float, str, float]],
    sections: Sequence[tuple[float, float, str, str]],
    key: tuple[int, Literal["major", "minor"]],
    origin: Literal["analysis", "oracle"],
    source_ir_id: str | None = None,
    quality: dict[str, float] | None = None,
) -> SourceScore:
    bm = BeatMap(beat_times, downbeat_index, beats_per_bar, bpm)
    bm.phase = bm.estimate_phase([r.on for r in melody + bass + harmony])
    dropped: dict[str, int] = {}
    gap = GRID if origin == "oracle" else TPB // 2  # transcribed offsets are unreliable: close gaps < an 8th
    mel = monophonize(_quantize(melody, bm, dropped, "melody"), "highest", dropped, "melody", gap)
    mel = absorb_glides(mel, dropped, "melody")
    bas = monophonize(_quantize(bass, bm, dropped, "bass"), "lowest", dropped, "bass", gap)
    bas = absorb_glides(bas, dropped, "bass")
    if origin == "analysis":
        mel = readable_grid(fix_octave_outliers(mel, dropped, "melody"), dropped, "melody")
        bas = readable_grid(fix_octave_outliers(bas, dropped, "bass"), dropped, "bass")
    har = merge_duplicates(_quantize(harmony, bm, dropped, "harmony"))
    mt = beats_per_bar * TPB
    end_tick = max([n.end for n in mel + bas + har] + [int(bm.tick(duration_s))] + [mt])
    n_measures = max(1, math.ceil(end_tick / mt))
    total = n_measures * mt

    # chords: snapped to beats, contiguous, no zero-length spans
    spans: list[ChordSpan] = []
    for on, off, label, conf in sorted(chords):
        s, e = _snap(bm.tick(on), TPB), _snap(bm.tick(off), TPB)
        s, e = max(0, s), min(total, e)
        if e <= s:
            continue
        root, q = parse_chord_label(label)
        if spans and spans[-1].end > s:
            spans[-1].end = s
            if spans[-1].end <= spans[-1].start:
                spans.pop()
        spans.append(ChordSpan(s, e, root, q, label, conf=conf))
    if not spans:  # no chord track (chorales, or analysis without chords): estimate from the notes
        span = mt // 2 if beats_per_bar % 2 == 0 else mt
        est = estimate_chords([(n.pitch, n.start, n.end) for n in mel + bas + har], span, total)
        fifths = key_fifths(*key)
        spans = [
            ChordSpan(s, e, r, q, chord_label(r, q, fifths), conf=min(1.0, max(0.0, sc))) for s, e, r, q, sc in est
        ]
    spans = [c for c in spans if c.end > c.start]
    for a, b in zip(spans, spans[1:], strict=False):  # close gaps by holding the previous chord
        if b.start > a.end:
            a.end = b.start
    if spans:
        spans[0].start = 0
        spans[-1].end = max(spans[-1].end, total)

    secs: list[SectionSpan] = []
    for on, off, label, fn in sorted(sections):
        m0 = max(0, int(round(bm.tick(on) / mt)))
        m1 = min(n_measures - 1, int(round(bm.tick(off) / mt)) - 1)
        if m1 < m0 or (secs and m0 <= secs[-1].start_measure):
            continue
        secs.append(SectionSpan(m0, m1, label, fn if fn in SECTION_FUNCS else "other"))
    if not secs:
        secs = [SectionSpan(0, n_measures - 1, "A", "other")]
    secs[0].start_measure = 0
    for sa, sb in zip(secs, secs[1:], strict=False):
        sa.end_measure = sb.start_measure - 1
    secs[-1].end_measure = n_measures - 1

    beat_s = [round(bm.seconds(k * TPB), 4) for k in range(n_measures * beats_per_bar + 1)]
    return SourceScore(
        title=title, beats_per_bar=beats_per_bar, beat_unit=beat_unit, bpm=round(bpm, 2), n_measures=n_measures,
        key_tonic=key[0], key_mode=key[1], melody=mel, bass=bas, harmony=har, chords=spans, sections=secs,
        origin=origin, source_ir_id=source_ir_id, quality={**(quality or {}), "grid_phase_ticks": round(bm.phase, 2)},
        notes_dropped=dropped, beat_seconds=beat_s,
    )  # fmt: skip


def from_analysis_ir(doc: IRDocument, *, title: str = "", min_harmony_conf: float = 0.2,
                     min_line_conf: float = 0.1) -> SourceScore:  # fmt: skip
    g = doc.global_
    notes = {n.id: n for n in doc.all_notes()}
    layer_ids: dict[str, set[str]] = {"melody": set(), "bass": set()}
    for layer in doc.layers:
        if layer.kind in layer_ids:
            layer_ids[layer.kind] |= set(layer.note_ids)
    harmony_ids = [
        n.id
        for p in doc.parts
        for v in p.voices
        if (v.role or "harmony") == "harmony"
        for n in v.events
        if n.id not in layer_ids["melody"] and n.id not in layer_ids["bass"]
    ]

    def raw(ids: Sequence[str], min_conf: float) -> list[RawNote]:
        out = []
        for i in ids:
            n = notes[i]
            if n.confidence < min_conf:
                continue
            out.append(RawNote(n.pitch.midi, n.start_s, n.start_s + n.duration_s, n.velocity, n.id, n.confidence))
        return sorted(out, key=lambda r: (r.on, r.pitch))

    mel = raw(sorted(layer_ids["melody"], key=lambda i: notes[i].start_s), min_line_conf)
    bas = raw(sorted(layer_ids["bass"], key=lambda i: notes[i].start_s), min_line_conf)
    har = raw(harmony_ids, min_harmony_conf)
    n_low = sum(1 for i in harmony_ids if notes[i].confidence < min_harmony_conf)

    ts = g.time_signatures[0] if g.time_signatures else None
    bpb, unit = (ts.numerator, ts.denominator) if ts else (4, 4)
    beats = [b.time_s for b in g.beat_grid]
    down = next((i for i, b in enumerate(g.beat_grid) if b.is_downbeat), 0)
    bpm = statistics.median([t.bpm for t in g.tempo_map]) if g.tempo_map else 120.0
    k = g.key_map[0] if g.key_map else None
    mode: Literal["major", "minor"] = "minor" if k and k.mode in ("minor", "dorian") else "major"
    key = (parse_pc(k.tonic), mode) if k else (0, "major")
    chords = [(c.time_s, c.end_s, f"{c.root}:{c.quality}" if c.root else "N", c.confidence) for c in g.chords]
    sections = [(s.start_s, s.end_s, s.label, s.function) for s in g.sections]

    def avg(xs: list[float]) -> float:
        return round(sum(xs) / len(xs), 3) if xs else 0.0

    quality = {
        "melody_confidence": avg([r.conf for r in mel]),
        "bass_confidence": avg([r.conf for r in bas]),
        "harmony_confidence": avg([r.conf for r in har]),
        "key_confidence": round(k.confidence, 3) if k else 0.0,
        "tempo_confidence": round(g.tempo_map[0].confidence, 3) if g.tempo_map else 0.0,
        "chord_confidence": avg([c.confidence for c in g.chords]),
    }
    sc = build_source_score(
        title=title, beat_times=beats, downbeat_index=down, beats_per_bar=bpb, beat_unit=unit, bpm=bpm,
        duration_s=g.duration_s, melody=mel, bass=bas, harmony=har, chords=chords, sections=sections, key=key,
        origin="analysis", source_ir_id=doc.id, quality=quality,
    )  # fmt: skip
    if n_low:
        sc.notes_dropped["harmony_low_confidence"] = n_low
    return sc


def _parse_key(s: str) -> tuple[int, Literal["major", "minor"]]:
    tonic, _, mode = s.partition(" ")
    return parse_pc(tonic), "minor" if mode.lower().startswith("min") else "major"


def from_ground_truth(gt: dict[str, Any]) -> SourceScore:
    """Evaluation datasets' annotation JSON (eval/scoremaker_eval/synth.py format) -> oracle SourceScore."""
    tracks: dict[str, list[list[float]]] = gt["tracks"]

    def raw(name: str) -> list[RawNote]:
        return [RawNote(int(p), float(on), float(off), int(v), f"{name}:{i}") for i, (p, on, off, v) in
                enumerate(tracks.get(name, []))]  # fmt: skip

    if "soprano" in tracks:  # 4-part chorale
        mel, bas, har = raw("soprano"), raw("bass"), raw("alto") + raw("tenor")
    else:
        mel, bas, har = raw("melody"), raw("bass"), raw("comp")
    beats = gt["beats"]
    downs = set(round(x, 3) for x in gt.get("downbeats", []))
    down = next((i for i, b in enumerate(beats) if round(b, 3) in downs), 0)
    chords = [(on, off, label, 1.0) for on, off, label in gt.get("chords", [])]
    sections = [(on, off, label, label) for on, off, label in gt.get("sections", [])]
    return build_source_score(
        title=gt.get("name", ""), beat_times=beats, downbeat_index=down, beats_per_bar=int(gt["beats_per_bar"]),
        beat_unit=4, bpm=float(gt["tempo_bpm"]), duration_s=float(gt["duration_s"]), melody=mel, bass=bas,
        harmony=har, chords=chords, sections=sections, key=_parse_key(gt["key"]), origin="oracle",
    )  # fmt: skip
