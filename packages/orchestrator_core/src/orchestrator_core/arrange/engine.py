"""Algorithmic layer: turns an ArrangementPlan into notes (both modes share this realiser).

Priority in preservation mode: melody > harmony progression > bassline > rhythm > secondary lines. Notes that
violate a member's constraints are octave-shifted, moved to another part or musically reworked (rhythm merged);
a note is only dropped when no part can play it, and every decision is written to the change history.
"""

from __future__ import annotations

import bisect
from collections import defaultdict
from dataclasses import dataclass

from .constraints import MemberSpec
from .plan import ArrangementPlan, Assignment, Pattern
from .score import GRID, TPB, ANote, ArrangedPart, ArrangedScore, ChangeEntry, ChordSpan, SNote, SourceScore
from .strategy import ArrangeSettings
from .theory import QUALITIES, chord_tones, scale_pcs
from .voicing import HVoice, Slice, voice_slices

VEL = {"pp": 40, "p": 52, "mp": 64, "mf": 76, "f": 92, "ff": 108}
ARPEGGIO_PATTERNS = {"arpeggio_up", "alberti", "broken_wide"}
LINE_ROLES = {"melody", "bass", "countermelody", "doubling"}


@dataclass
class Placed:
    start: int
    end: int
    pitch: int
    part: int
    staff: int


class Timeline:
    """Sorted (start, end, pitch, part, staff) lookups for the melody / bass that have been placed."""

    def __init__(self) -> None:
        self.items: list[Placed] = []
        self._starts: list[int] = []

    def add(self, p: Placed) -> None:
        i = bisect.bisect_right(self._starts, p.start)
        self._starts.insert(i, p.start)
        self.items.insert(i, p)

    def at(self, tick: int, part: int | None = None, staff: int | None = None) -> Placed | None:
        i = bisect.bisect_right(self._starts, tick) - 1
        while i >= 0 and i >= bisect.bisect_right(self._starts, tick) - 8:
            it = self.items[i]
            if it.start <= tick < it.end and (part is None or it.part == part) and (staff is None or it.staff == staff):
                return it
            i -= 1
        return None


class Realizer:
    def __init__(self, src: SourceScore, specs: list[MemberSpec], st: ArrangeSettings, plan: ArrangementPlan) -> None:
        self.src, self.specs, self.st, self.plan = src, specs, st, plan
        self.t = plan.global_.transpose_semitones
        self.mt = src.measure_ticks
        self.parts = [ArrangedPart(s.index, s.member_id, s.instrument_id, s.label, roles_by_section=[]) for s in specs]
        self.changes: list[ChangeEntry] = []
        self.chords = [
            ChordSpan(
                c.start, c.end, None if c.root is None else (c.root + self.t) % 12, c.quality, c.label, conf=c.conf
            )
            for c in src.chords
        ]
        self.sec_of_measure = [src.section_of_measure(m) for m in range(src.n_measures)]
        self.melody_tl = Timeline()
        self.bass_tl = Timeline()
        self.busy: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)  # (part, staff)
        self.spt = src.seconds_per_tick()
        self.rng_state = st.seed or 1
        self.harm_src = [SNote(n.pitch + self.t, n.start, n.dur, n.vel, n.id, n.src, n.conf) for n in src.harmony]
        self.key_pcs = scale_pcs((src.key_tonic + self.t) % 12, src.key_mode)
        self.arp_bass_secs: set[int] = set()
        for sp in plan.sections:
            for a in sp.assignments:
                self.parts[int(a.part_id)].roles_by_section.append(a.role)

    # ------------------------------------------------------------------ helpers
    def assignment(self, sec: int, part: int) -> Assignment:
        return next(a for a in self.plan.sections[sec].assignments if int(a.part_id) == part)

    def vel(self, tick: int, boost: int = 0) -> int:
        m = min(self.src.n_measures - 1, tick // self.mt)
        return max(20, min(120, VEL[self.plan.sections[self.sec_of_measure[m]].dynamics] + boost))

    def log(
        self,
        src_id: str | None,
        layer: str,
        action: str,
        reason: str,
        part: int | None = None,
        tick: int | None = None,
        before: int | None = None,
        after: int | None = None,
    ) -> None:
        self.changes.append(
            ChangeEntry(
                source_id=src_id,
                layer=layer,
                action=action,  # type: ignore[arg-type]
                reason=reason,
                part=self.specs[part].label if part is not None else None,
                measure=(tick // self.mt + 1) if tick is not None else None,
                pitch_before=before,
                pitch_after=after,
            )
        )

    def free(self, part: int, s: int, e: int, staff: int = 1) -> bool:
        return all(e <= a or s >= b for a, b in self.busy[(part, staff)])

    def holder(self, role: str, m: int) -> tuple[int, int] | None:
        """(part index, staff) holding a line role in measure m, honouring rest constraints with backups."""
        sec = self.sec_of_measure[m]
        a = next(
            (
                a
                for a in self.plan.sections[sec].assignments
                if a.role == role or (a.staff_roles and role in a.staff_roles)
            ),
            None,
        )
        cands: list[tuple[int, int]] = []
        if a is not None:
            pi = int(a.part_id)
            staff = (a.staff_roles.index(role) + 1) if a.staff_roles and role in a.staff_roles else 1
            cands.append((pi, staff))
        if role == "melody":
            cands += [(int(b), 1) for b in self.plan.global_.melody_backups]
        elif role == "bass" and a is not None:
            others = sorted((s for s in self.specs if s.index != int(a.part_id)), key=lambda s: s.center)
            cands += [(s.index, 2 if s.is_keyboard else 1) for s in others if s.lo <= 48]
        for pi, staff in cands:
            if not self.specs[pi].resting(m):
                return pi, staff
        return None

    # ------------------------------------------------------------------ lines (melody / bass)
    def place_line(self, notes: list[SNote], layer: str, prefer_low: bool = False) -> None:
        segs: list[tuple[tuple[int, int] | None, list[SNote]]] = []
        for n in sorted(notes, key=lambda n: n.start):
            h = self.holder(layer, min(self.src.n_measures - 1, n.start // self.mt))
            if segs and segs[-1][0] == h and (not segs[-1][1] or n.start - segs[-1][1][-1].end < TPB):
                segs[-1][1].append(n)
            else:
                segs.append((h, [n]))
        # one global octave per holder keeps the register relations between sections (e.g. a chorus an octave
        # above the verse); a phrase deviates only when it does not fit the comfortable range with it
        glob: dict[int, int] = {}
        by_holder: dict[int, list[int]] = defaultdict(list)
        for h, seg in segs:
            if h is not None:
                by_holder[h[0]] += [n.pitch + self.t for n in seg]
        for pi, ps in by_holder.items():
            glob[pi] = self._phrase_shift(ps, self.specs[pi], None, prefer_low)
        prev_shift: dict[int, int] = {}
        for h, seg in segs:
            if h is None:
                for n in seg:
                    self.log(
                        n.id,
                        layer,
                        "dropped",
                        "이 구간에 해당 역할을 맡을 수 있는 (쉬지 않는) 악기가 없음",
                        tick=n.start,
                        before=n.pitch + self.t,
                    )
                continue
            pi, staff = h
            s = self.specs[pi]
            pitches = [n.pitch + self.t for n in seg]
            g = glob[pi]
            if all(s.comfort_lo <= p + g <= s.comfort_hi for p in pitches):
                shift = g
            else:
                shift = self._phrase_shift(pitches, s, prev_shift.get(pi, g), prefer_low)
            prev_shift[pi] = shift
            prev_p: int | None = None
            for n in seg:
                p0 = n.pitch + self.t
                p = p0 + shift
                op = "octave_shift" if shift else ("transposed" if self.t else "copy")
                if not (s.lo <= p <= s.hi):
                    alts = [q for q in (p - 12, p + 12, p - 24, p + 24) if s.lo <= q <= s.hi]
                    if alts:
                        q = min(alts, key=lambda q: abs(q - (prev_p if prev_p is not None else s.center)))
                        self.log(n.id, layer, "octave_shifted", "개별 음이 음역 밖 → 옥타브 이동", pi, n.start, p0, q)
                        p, op = q, "octave_shift"
                    else:
                        if self._move_elsewhere(n, p0, layer, exclude=pi):
                            continue
                        self.log(n.id, layer, "dropped", "어떤 파트의 음역에도 들어가지 않음", pi, n.start, p0)
                        continue
                elif shift:
                    self.log(
                        n.id,
                        layer,
                        "octave_shifted",
                        f"프레이즈 단위 옥타브 이동({shift // 12:+d}) — 악기 편안 음역",
                        pi,
                        n.start,
                        p0,
                        p,
                    )
                else:
                    self.log(n.id, layer, "kept", "원음 유지", pi, n.start, p0, p)
                self._add_line_note(pi, staff, p, n, layer, op, (p - p0) // 12)
                prev_p = p

    def _phrase_shift(self, pitches: list[int], s: MemberSpec, prev: int | None, prefer_low: bool) -> int:
        best, bs = 0, -1e9
        mean = sum(pitches) / len(pitches)
        target = (s.comfort_lo + 9) if prefer_low else s.center
        for k in range(-3, 4):
            sh = 12 * k
            c = sum(1 for p in pitches if s.comfort_lo <= p + sh <= s.comfort_hi) / len(pitches)
            a = sum(1 for p in pitches if s.lo <= p + sh <= s.hi) / len(pitches)
            # register: lines sit near the instrument's sweet spot (a melody low in the range leaves no room for
            # the accompaniment underneath); voices stay closer to the original register
            w_reg = 0.1 if s.family == "voice" else 0.25
            sc = (
                c
                + 2.0 * a
                - w_reg * abs(mean + sh - target) / 12
                - (0.3 * abs(sh - prev) / 12 if prev is not None else 0)
            )
            sc -= 0.04 * abs(k)  # stay near the original register when it fits
            if sc > bs:
                best, bs = sh, sc
        return best

    def _move_elsewhere(self, n: SNote, p0: int, layer: str, exclude: int) -> bool:
        m = n.start // self.mt
        for s in sorted(self.specs, key=lambda s: ("melody" not in s.roles_suitable, abs(s.center - p0))):
            if s.index == exclude or s.resting(m) or not self.free(s.index, n.start, n.end):
                continue
            for q in (p0, p0 - 12, p0 + 12):
                if s.lo <= q <= s.hi:
                    self.log(
                        n.id, layer, "moved", f"원 담당 악기 음역 밖 → {s.label}(으)로 이동", s.index, n.start, p0, q
                    )
                    self._add_line_note(s.index, 1, q, n, layer, "split", (q - p0) // 12)
                    return True
        return False

    def _add_line_note(self, pi: int, staff: int, p: int, n: SNote, layer: str, op: str, octs: int) -> None:
        boost = 8 if layer == "melody" else 0
        an = ANote(
            pitch=p,
            start=n.start,
            dur=n.dur,
            vel=self.vel(n.start, boost),
            op=op,  # type: ignore[arg-type]
            src=(n.id,),
            octave_shift=octs,
            staff=staff,
            layer=layer,
        )
        self.parts[pi].notes.append(an)
        self.busy[(pi, staff)].append((n.start, n.end))
        (self.melody_tl if layer == "melody" else self.bass_tl).add(Placed(n.start, n.end, p, pi, staff))

    # ------------------------------------------------------------------ bass
    def realize_bass(self) -> None:
        orig: list[SNote] = []
        gen_secs: dict[int, Pattern] = {}
        for i, sp in enumerate(self.plan.sections):
            a = next(
                (a for a in sp.assignments if a.role == "bass" or (a.staff_roles and "bass" in a.staff_roles)), None
            )
            if a is None:
                continue
            if a.pattern in ARPEGGIO_PATTERNS and self.specs[int(a.part_id)].is_keyboard:
                self.arp_bass_secs.add(i)  # the left-hand broken chord carries the bass (root first)
            elif a.pattern in self._bass_patterns():
                gen_secs[i] = a.pattern
            else:
                orig += [
                    n
                    for n in self.src.bass
                    if self.sec_of_measure[min(self.src.n_measures - 1, n.start // self.mt)] == i
                ]
        has_holder = any(self.holder("bass", m) for m in range(self.src.n_measures))
        if not has_holder:
            for n in self.src.bass:
                self.log(
                    n.id,
                    "bass",
                    "dropped",
                    "편성에 베이스 음역을 맡을 악기가 없음 → 화성 최저성부가 근음을 우선 배치",
                    tick=n.start,
                    before=n.pitch + self.t,
                )
            return
        self.place_line(orig, "bass", prefer_low=True)
        prev = None
        for c in self.chords:
            if c.root is None:
                continue
            for m in range(c.start // self.mt, (c.end - 1) // self.mt + 1):
                sec = self.sec_of_measure[min(m, self.src.n_measures - 1)]
                if sec not in gen_secs:
                    continue
                h = self.holder("bass", m)
                if h is None:
                    continue
                s0, e0 = max(c.start, m * self.mt), min(c.end, (m + 1) * self.mt)
                prev = self._bass_pattern(gen_secs[sec], c, s0, e0, h, prev)
        # source bass notes in generated sections: record what happened to them
        for n in self.src.bass:
            sec = self.sec_of_measure[min(self.src.n_measures - 1, n.start // self.mt)]
            if sec in gen_secs:
                hit = self.bass_tl.at(n.start)
                ok = hit is not None and hit.pitch % 12 == (n.pitch + self.t) % 12
                self.log(
                    n.id,
                    "bass",
                    "simplified" if ok else "merged",
                    f"스타일 베이스 패턴({gen_secs[sec]})으로 재구성" + ("" if ok else " — 코드 근음 중심으로 대체"),
                    hit.part if hit else None,
                    n.start,
                    n.pitch + self.t,
                    hit.pitch if hit else None,
                )

    @staticmethod
    def _bass_patterns() -> set[str]:
        return {"root_whole", "root_half", "root_fifth", "root_eighths", "walking"}

    def _bass_pattern(
        self, pat: str, c: ChordSpan, s0: int, e0: int, h: tuple[int, int], prev: int | None
    ) -> int | None:
        pi, staff = h
        s = self.specs[pi]
        assert c.root is not None
        target = prev if prev is not None else s.comfort_lo + 7
        cands = [p for p in range(s.lo, min(s.hi, s.comfort_lo + 19) + 1) if p % 12 == c.root]
        if not cands:
            return prev
        root = min(cands, key=lambda p: abs(p - target) + 0.5 * s.range_cost(p))
        fifth = root + 7 if root + 7 <= s.hi else root - 5
        tones = sorted(chord_tones(c.root, c.quality))
        seq: list[tuple[int, int, int]] = []
        span_len = e0 - s0
        if pat == "root_whole" or span_len < TPB:
            seq = [(s0, span_len, root)]
        elif pat in ("root_half", "root_fifth"):
            half = 2 * TPB if self.src.beats_per_bar % 2 == 0 else 3 * TPB
            k = 0
            for t in range(s0, e0, half):
                p = fifth if (pat == "root_fifth" and k % 2 == 1) else root
                seq.append((t, min(half, e0 - t), p))
                k += 1
        elif pat == "root_eighths":
            step = max(TPB // 2, s.min_dur)
            seq = [(t, min(step, e0 - t), root) for t in range(s0, e0, step)]
        elif pat == "walking":
            nxt = next((x for x in self.chords if x.start >= e0 and x.root is not None), None)
            third = next((root + iv for iv in (3, 4) if (c.root + iv) % 12 in tones), root + 4)
            line = [root, third, fifth]
            k = 0
            for t in range(s0, e0, TPB):
                if t + TPB >= e0 and nxt is not None and nxt.root is not None:
                    tgt = min(
                        (p for p in range(root - 12, root + 13) if p % 12 == nxt.root), key=lambda p: abs(p - root)
                    )
                    p = tgt - 1 if tgt - 1 >= s.lo else tgt + 1  # chromatic approach
                else:
                    p = line[k % len(line)]
                p = p if s.lo <= p <= s.hi else root
                seq.append((t, min(TPB, e0 - t), p))
                k += 1
        else:
            seq = [(s0, span_len, root)]
        for t, d, p in seq:
            if d <= 0 or not self.free(pi, t, t + d, staff):
                continue
            an = ANote(
                pitch=p,
                start=t,
                dur=d,
                vel=self.vel(t),
                op="generated_texture",
                generator=f"bass.{pat}",
                staff=staff,
                layer="bass",
            )
            self.parts[pi].notes.append(an)
            self.busy[(pi, staff)].append((t, t + d))
            self.bass_tl.add(Placed(t, t + d, p, pi, staff))
        return root

    # ------------------------------------------------------------------ countermelody / doubling
    def realize_counter_and_doubling(self) -> None:
        for i, sp in enumerate(self.plan.sections):
            sec = self.src.sections[i]
            s0, e0 = sec.start_measure * self.mt, (sec.end_measure + 1) * self.mt
            for a in sp.assignments:
                pi = int(a.part_id)
                if a.role == "countermelody":
                    self._counterline(pi, s0, e0, moving=a.pattern == "counterline")
                elif a.role == "doubling":
                    self._doubling(pi, s0, e0)

    def _counterline(self, pi: int, s0: int, e0: int, moving: bool) -> None:
        s = self.specs[pi]
        beat = TPB if s.min_dur <= TPB else 2 * TPB
        slots: list[tuple[int, int, ChordSpan]] = []
        for c in self.chords:
            if c.root is None or c.end <= s0 or c.start >= e0:
                continue
            a, b = max(c.start, s0), min(c.end, e0)
            if not moving:
                for m in range(a // self.mt, (b - 1) // self.mt + 1):
                    x, y = max(a, m * self.mt), min(b, (m + 1) * self.mt)
                    if y > x:
                        slots.append((x, y - x, c))
            else:
                for t in range(a, b, beat):
                    slots.append((t, min(beat, b - t), c))
        if not slots:
            return
        # melody activity per slot: the line moves where the melody holds or rests
        prev: int | None = None
        cands_per: list[list[int]] = []
        for t, d, c in slots:
            tones = chord_tones(c.root, c.quality)  # type: ignore[arg-type]
            mel = self.melody_tl.at(t)
            hi = min(s.comfort_hi, (mel.pitch - 3) if mel else s.comfort_hi)
            lo = s.comfort_lo
            if moving and self._melody_onsets(t, t + d) == 0:
                pcs = set(tones) | self.key_pcs
            else:
                pcs = {pc for pc, f in tones.items() if f in ("3rd", "7th")} or set(tones)
            cs = [p for p in range(lo, max(lo, hi) + 1) if p % 12 in pcs]
            cands_per.append(cs or [p for p in range(s.comfort_lo, s.comfort_hi + 1) if p % 12 in tones])
        # Viterbi over slots
        inf = 1e18
        costs: list[dict[int, float]] = []
        backs: list[dict[int, int]] = []
        for k, (t, _d, c) in enumerate(slots):
            tones = chord_tones(c.root, c.quality)  # type: ignore[arg-type]
            mel = self.melody_tl.at(t)
            cur: dict[int, float] = {}
            bk: dict[int, int] = {}
            for p in cands_per[k]:
                st_cost = s.range_cost(p) + abs(p - s.center) * 0.02
                if p % 12 not in tones and (t % TPB == 0):
                    st_cost += 0.8
                if mel is not None:
                    iv = (mel.pitch - p) % 12
                    st_cost += {0: 2.0, 1: 1.2, 2: 0.6, 11: 1.0, 6: 0.4}.get(iv, 0.0) - (
                        0.2 if iv in (3, 4, 8, 9) else 0
                    )
                if k == 0:
                    cur[p], bk[p] = st_cost, -1
                    continue
                best, arg = inf, -1
                for q, cq in costs[-1].items():
                    step = abs(p - q)
                    tc = 0.0 if step <= 2 else (0.3 if step <= 4 else (0.8 if step <= 7 else 2.0))
                    if moving and step == 0:
                        tc += 0.4  # a counterline should move where it is meant to move
                    pm = self.melody_tl.at(slots[k - 1][0])
                    if mel and pm and (mel.pitch - pm.pitch) * (p - q) > 0:
                        tc += 0.3  # similar motion with the melody
                        if (mel.pitch - p) % 12 in (0, 7) and (pm.pitch - q) % 12 in (0, 7):
                            tc += 1.5  # parallel perfect interval
                    if cq + tc < best:
                        best, arg = cq + tc, q
                cur[p], bk[p] = best + st_cost, arg
            costs.append(cur)
            backs.append(bk)
        if not costs[-1]:
            return
        p = min(costs[-1], key=lambda q: costs[-1][q])
        path = [p]
        for k in range(len(slots) - 1, 0, -1):
            p = backs[k][p]
            path.append(p)
        path.reverse()
        out: list[ANote] = []
        for (t, d, _), p in zip(slots, path, strict=True):
            if prev is not None and out and out[-1].pitch == p and out[-1].end == t and not moving:
                out[-1].dur += d
                continue
            if self.free(pi, t, t + d):
                out.append(
                    ANote(
                        pitch=p,
                        start=t,
                        dur=d,
                        vel=self.vel(t, -4),
                        op="generated_counterline",
                        generator="counter." + ("line" if moving else "guide_tones"),
                        layer="counter",
                    )
                )
            prev = p
        self.parts[pi].notes += out
        self.busy[(pi, 1)] += [(n.start, n.end) for n in out]
        if out:
            self.log(
                None,
                "counter",
                "generated",
                f"대선율 생성 ({'움직이는 선율' if moving else '가이드 톤'}) {len(out)}음",
                pi,
                s0,
            )

    def _melody_onsets(self, a: int, b: int) -> int:
        return sum(1 for it in self.melody_tl.items if a <= it.start < b)

    def _doubling(self, pi: int, s0: int, e0: int) -> None:
        s = self.specs[pi]
        n = 0
        for it in list(self.melody_tl.items):
            if not (s0 <= it.start < e0) or it.part == pi:
                continue
            for q in (it.pitch - 12, it.pitch + 12, it.pitch):
                if s.comfort_lo <= q <= s.comfort_hi and self.free(pi, it.start, it.end):
                    self.parts[pi].notes.append(
                        ANote(
                            pitch=q,
                            start=it.start,
                            dur=it.end - it.start,
                            vel=self.vel(it.start, -6),
                            op="copy",
                            generator="doubling",
                            layer="texture",
                        )
                    )
                    self.busy[(pi, 1)].append((it.start, it.end))
                    n += 1
                    break
        if n:
            self.log(None, "melody", "generated", f"멜로디 옥타브 더블링 {n}음", pi, s0)

    # ------------------------------------------------------------------ harmony
    def _reharmonize(self) -> None:
        tonic = (self.src.key_tonic + self.t) % 12
        minor = self.src.key_mode == "minor"
        subs = (
            {0: (8, "maj"), 5: (0, "min"), 3: (10, "maj")}
            if minor
            else {0: (9, "min"), 5: (2, "min"), 9: (5, "maj"), 7: (7, "7")}
        )
        for i, sp in enumerate(self.plan.sections):
            if not sp.reharmonize:
                continue
            sec = self.src.sections[i]
            s0, e0 = sec.start_measure * self.mt, (sec.end_measure + 1) * self.mt
            for c in self.chords:
                if c.root is None or not (s0 <= c.start < e0):
                    continue
                deg = (c.root - tonic) % 12
                if deg not in subs:
                    continue
                nroot, nq = subs[deg]
                nroot = (tonic + nroot) % 12
                new_tones = set(chord_tones(nroot, nq))
                mel = [it for it in self.melody_tl.items if c.start <= it.start < c.end and it.start % TPB == 0]
                if mel and sum(1 for it in mel if it.pitch % 12 in new_tones) < 0.7 * len(mel):
                    continue  # the melody would clash with the substitute chord
                if (nroot, nq) == (c.root, c.quality):
                    continue
                old = c.label
                c.root, c.quality = nroot, nq
                c.label = f"reharm:{nroot}:{nq}"
                self.log(
                    None,
                    "harmony",
                    "revoiced",
                    f"재화성: {old} → 대리화음 (반복 구간 변화, 멜로디 코드톤 검사 통과)",
                    tick=c.start,
                )

    def realize_harmony(self) -> None:
        if any(sp.reharmonize for sp in self.plan.sections):
            self._reharmonize()
        # group consecutive sections that share the same harmony voice set
        groups: list[tuple[tuple[tuple[int, int, str], ...], int, int]] = []
        for i, sp in enumerate(self.plan.sections):
            key = tuple(sorted(self._harmony_slots(sp.assignments)))
            sec = self.src.sections[i]
            s0, e0 = sec.start_measure * self.mt, (sec.end_measure + 1) * self.mt
            if groups and groups[-1][0] == key and groups[-1][2] == s0:
                groups[-1] = (key, groups[-1][1], e0)
            else:
                groups.append((key, s0, e0))
        for key, s0, e0 in groups:
            self._harmony_group(list(key), s0, e0)

    def _harmony_slots(self, assigns: list[Assignment]) -> list[tuple[int, int, str]]:
        """(part, staff, pattern) for every harmony-producing slot in a section."""
        out = []
        n_line = sum(
            1
            for a in assigns
            if a.role not in LINE_ROLES and a.role != "rest" and not self.specs[int(a.part_id)].is_keyboard
        )
        for a in assigns:
            pi = int(a.part_id)
            s = self.specs[pi]
            if s.is_keyboard and a.staff_roles:
                rh, lh = a.staff_roles
                if rh == "melody":
                    out.append((pi, 1, "under_melody"))
                elif rh not in LINE_ROLES:
                    out.append((pi, 1, a.pattern if lh == "bass" or a.pattern not in ARPEGGIO_PATTERNS else "sustain"))
                if lh == "bass":
                    if a.pattern in ARPEGGIO_PATTERNS:
                        out.append((pi, 2, a.pattern))
                    elif n_line < 2:
                        out.append((pi, 2, "over_bass"))
                elif lh not in LINE_ROLES:
                    pat = (
                        a.pattern
                        if (rh != "melody" and a.pattern in ARPEGGIO_PATTERNS)
                        else ("original" if a.pattern == "original" else "sustain")
                    )
                    if rh == "melody" and not self.st.is_preservation and a.pattern == "original":
                        pat = "original"
                    out.append((pi, 2, pat))
            elif a.role not in LINE_ROLES and a.role != "rest":
                out.append((pi, 1, a.pattern))
        return out

    def _voice_for(self, pi: int, staff: int, pat: str, n_line: int) -> HVoice:
        s = self.specs[pi]
        if s.is_keyboard:
            total = s.poly
            rh_cap, lh_cap = max(1, total // 2), max(1, total - total // 2)
            span = s.hand_span or 12
            if staff == 1:
                if pat == "under_melody":
                    return HVoice(
                        (pi, 1),
                        max(s.lo, 52),
                        min(s.hi, 88),
                        max(1, min(3, rh_cap - 1)),
                        64,
                        s.range_cost,
                        span,
                        "below_melody",
                    )
                return HVoice((pi, 1), max(s.lo, 53), min(s.hi, 84), min(3, rh_cap), 66, s.range_cost, span)
            if pat == "over_bass":
                return HVoice(
                    (pi, 2),
                    max(s.lo, 40),
                    min(s.hi, 67),
                    max(1, min(2, lh_cap - 1)),
                    52,
                    s.range_cost,
                    span,
                    "above_bass",
                )
            return HVoice((pi, 2), max(s.lo, 36), min(s.hi, 64), min(3, lh_cap), 50, s.range_cost, span)
        cap = 1
        if s.poly >= 3 and s.family == "plucked":
            cap = min(s.poly, 4)
        elif s.poly >= 2 and n_line == 1 and s.family == "strings_bowed" and s.difficulty != "beginner":
            cap = 2  # a single string harmony part may use double stops to complete the chord
        center = min(s.center, s.comfort_hi - 5)
        return HVoice((pi, staff), s.lo, s.hi, cap, center, s.range_cost, 12 if cap <= 2 else 14)

    def _harmony_group(self, slots: list[tuple[int, int, str]], s0: int, e0: int) -> None:
        if not slots:
            self._log_harmony_uncovered(s0, e0, "화성을 맡을 파트가 없는 구간")
            return
        n_line = sum(1 for pi, _, _ in slots if not self.specs[pi].is_keyboard)
        joint = [(pi, st_, pat) for pi, st_, pat in slots if pat not in ARPEGGIO_PATTERNS]
        arps = [(pi, st_, pat) for pi, st_, pat in slots if pat in ARPEGGIO_PATTERNS]
        use_orig = any(p in ("original", "under_melody", "over_bass") for _, _, p in joint) and (
            self.st.is_preservation or self.st.fidelity >= 80 or any(p == "original" for _, _, p in joint)
        )
        slices = self._slices(s0, e0, use_orig)
        voices = sorted((self._voice_for(pi, st_, pat, n_line) for pi, st_, pat in joint), key=lambda v: -v.center)
        pat_of = {(pi, st_): pat for pi, st_, pat in joint}
        if voices and slices:
            voiced = voice_slices(voices, slices)
            for vi, v in enumerate(voices):
                pat = pat_of[v.key]
                self._render_voice(v, pat, slices, [vs[vi] for vs in voiced])
        for pi, st_, pat in arps:
            self._render_arpeggio(pi, st_, pat, s0, e0)

    def _slices(self, s0: int, e0: int, use_orig: bool) -> list[Slice]:
        has_bass = len(self.bass_tl.items) > 0
        out: list[Slice] = []
        src = [n for n in self.harm_src if s0 <= n.start < e0 or (n.start < s0 < n.end)]
        # transcribed accompaniment rhythm is too noisy to notate: follow the chord track, keep the source's
        # pitch classes (rhythm ranks below harmony in the preservation priorities)
        reliable = self.src.origin == "oracle"
        bounds: list[tuple[int, int, bool]] = []  # (start, end, from_source)
        if src and use_orig and reliable:
            onsets = sorted({n.start for n in src})
            for i, t in enumerate(onsets):
                nxt = onsets[i + 1] if i + 1 < len(onsets) else min(e0, max(n.end for n in src if n.start == t))
                bounds.append((t, max(t + GRID, nxt), True))
            # gaps of >= 1 measure without source harmony: fill from the chord track
            filled: list[tuple[int, int, bool]] = []
            cur = s0
            for bd in bounds:
                if bd[0] - cur >= self.mt:
                    filled += [
                        (max(c.start, cur), min(c.end, bd[0]), False)
                        for c in self.chords
                        if c.end > cur and c.start < bd[0]
                    ]
                filled.append(bd)
                cur = max(cur, bd[1])
            if e0 - cur >= self.mt:
                filled += [
                    (max(c.start, cur), min(c.end, e0), False) for c in self.chords if c.end > cur and c.start < e0
                ]
            bounds = sorted(filled)
        else:
            for c in self.chords:
                if c.end <= s0 or c.start >= e0:
                    continue
                a, b = max(c.start, s0), min(c.end, e0)
                for m in range(a // self.mt, (b - 1) // self.mt + 1):  # one slice per chord per measure
                    x, y = max(a, m * self.mt), min(b, (m + 1) * self.mt)
                    if y > x:
                        bounds.append((x, y, False))
        for a, b, from_src in bounds:
            if b <= a:
                continue
            cs = next((x for x in self.chords if x.start <= a < x.end), None)
            tones = chord_tones(cs.root, self._q(cs, a)) if cs and cs.root is not None else {}
            weights: dict[int, float] = {}
            order: list[int] = []
            if not from_src and src and not reliable:
                # duration-weighted source pitch classes inside the slice (tensions of the original survive)
                occ: dict[int, int] = defaultdict(int)
                for n in src:
                    ov = min(n.end, b) - max(n.start, a)
                    if ov > 0:
                        occ[n.pitch % 12] += ov
                for pc, ov in occ.items():
                    if pc not in tones and ov >= 0.5 * (b - a):
                        tones = {**tones, pc: "tension"}
            if from_src:
                sounding = {n.pitch % 12 for n in src if n.start <= a < n.end}
                for pc in sounding:
                    f = tones.get(pc)
                    weights[pc] = {"3rd": 3.0, "7th": 2.0, "root": 1.0 if has_bass else 2.5, "5th": 0.6}.get(
                        f or "", 0.8
                    )
                for pc in tones:
                    weights.setdefault(pc, 0.3)
            else:
                for pc, f in tones.items():
                    weights[pc] = {"3rd": 3.0, "7th": 2.0, "root": 1.0 if has_bass else 2.5, "5th": 0.6}.get(f, 0.7)
            if not weights:
                continue
            order = sorted(weights, key=lambda pc: -weights[pc])
            mel = self.melody_tl.at(a)
            bas = self.bass_tl.at(a)
            anchors: dict[tuple[int, int], int] = {}
            if mel is not None:
                anchors[(mel.part, mel.staff)] = mel.pitch
            if bas is not None:
                anchors[(bas.part, bas.staff)] = bas.pitch
            third = next((pc for pc, f in tones.items() if f == "3rd"), None)
            out.append(
                Slice(
                    a,
                    b,
                    order,
                    weights,
                    mel.pitch if mel else None,
                    bas.pitch if bas else None,
                    anchors,
                    third,
                    from_src=from_src,
                    onset_pcs={n.pitch % 12 for n in src if n.start == a} if from_src else set(tones),
                    src_dur=max((n.dur for n in src if n.start == a), default=b - a),
                )
            )
        return out

    def _q(self, c: ChordSpan, tick: int) -> str:
        if self.st.style == "jazz_light" and not self.st.is_preservation and c.root is not None:
            if c.quality == "maj":
                tonic = (self.src.key_tonic + self.t) % 12
                return "7" if (c.root - tonic) % 12 == 7 else "maj7"
            if c.quality == "min":
                return "min7"
        return c.quality

    def _units(self, pat: str, a: int, b: int, s: MemberSpec) -> list[tuple[int, int]]:
        bpb = self.src.beats_per_bar
        if pat in ("sustain", "under_melody", "over_bass", "original"):
            return [(a, b - a)]
        if pat == "half_notes":
            step = 2 * TPB if bpb % 2 == 0 else bpb * TPB
        elif pat in ("repeated_quarters", "strum_quarters"):
            step = TPB
        elif pat == "repeated_eighths":
            step = max(TPB // 2, s.min_dur)
        elif pat == "offbeat_comp":
            offs = [(int(1.5 * TPB), TPB), (3 * TPB, TPB)] if bpb == 4 else [(TPB * k, TPB) for k in range(1, bpb)]
            out = []
            for m in range(a // self.mt, (b - 1) // self.mt + 1):
                for o, d in offs:
                    t = m * self.mt + o
                    if a <= t < b:
                        out.append((t, min(d, b - t)))
            return out
        elif pat == "strum_ballad":
            offs = [(0, 2 * TPB), (2 * TPB, TPB), (3 * TPB, TPB)] if bpb == 4 else [(k * TPB, TPB) for k in range(bpb)]
            out = []
            for m in range(a // self.mt, (b - 1) // self.mt + 1):
                for o, d in offs:
                    t = m * self.mt + o
                    if a <= t < b:
                        out.append((t, min(d, b - t)))
            return out or [(a, b - a)]
        else:
            return [(a, b - a)]
        first = a + (-(a % step) % step) if a % step else a
        out = [(a, first - a)] if first > a else []
        out += [(t, min(step, b - t)) for t in range(first, b, step)]
        return [(t, d) for t, d in out if d > 0]

    def _render_voice(self, v: HVoice, pat: str, slices: list[Slice], pitches: list[tuple[int, ...]]) -> None:
        pi, staff = v.key
        s = self.specs[pi]
        out: list[ANote] = []
        last: dict[int, ANote] = {}
        for sl, ps in zip(slices, pitches, strict=True):
            if not ps:
                continue
            gen = not sl.from_src
            op = "generated_texture" if (gen or pat not in ("original", "under_melody", "over_bass")) else "revoice"
            if pat in ("original", "under_melody", "over_bass") and sl.from_src:
                units = [(sl.start, min(sl.end - sl.start, max(GRID, sl.src_dur)))]
            elif pat in ("original", "under_melody", "over_bass"):
                units = [(sl.start, sl.end - sl.start)]
            else:
                units = self._units(pat, sl.start, sl.end, s)
            for t, d in units:
                if not self.free(pi, t, t + d, staff) and v.anchor is None:
                    continue
                # the block (all pitches of this voice) is held or re-attacked as a unit, so a hand/double stop
                # never splits into different rhythms
                prev_blk = [last[p] for p in ps if p in last]
                same = len(prev_blk) == len(ps) and len(last) == len(ps) and all(n.end == t for n in prev_blk)
                hold = pat in ("sustain", "under_melody", "over_bass") or (
                    pat == "original" and sl.from_src and not any(p % 12 in sl.onset_pcs for p in ps)
                )
                if same and hold:
                    for n in prev_blk:
                        n.dur += d
                    continue
                last = {}
                for p in ps:
                    an = ANote(
                        pitch=p,
                        start=t,
                        dur=d,
                        vel=self.vel(t, -10),
                        op=op,  # type: ignore[arg-type]
                        generator=None if op == "revoice" else f"harmony.{pat}",
                        staff=staff,
                        layer="harmony",
                    )
                    out.append(an)
                    last[p] = an
        self.parts[pi].notes += out

    def _render_arpeggio(self, pi: int, staff: int, pat: str, s0: int, e0: int) -> None:
        s = self.specs[pi]
        if s.is_keyboard:
            other_bass = any(it.part != pi for it in self.bass_tl.items[:50])
            lh_lo = 48 if other_bass else 36  # stay out of the bass instrument's register
            lo, hi = (max(s.lo, lh_lo), min(s.hi, 69)) if staff == 2 else (max(s.lo, 53), min(s.hi, 81))
        else:
            lo, hi = s.comfort_lo, s.comfort_hi
        step = max(TPB // 2, s.min_dur)
        base_prev: int | None = None
        out: list[ANote] = []
        for c in self.chords:
            if c.root is None or c.end <= s0 or c.start >= e0:
                continue
            q = self._q(c, c.start)
            ivs = QUALITIES.get(q, QUALITIES["maj"])
            a, b = max(c.start, s0), min(c.end, e0)
            for m in range(a // self.mt, (b - 1) // self.mt + 1):
                x, y = max(a, m * self.mt), min(b, (m + 1) * self.mt)
                if y <= x:
                    continue
                target = base_prev if base_prev is not None else lo + 5
                bases = [p for p in range(lo, hi - 7) if p % 12 == c.root]
                if not bases:
                    continue
                base = min(bases, key=lambda p: abs(p - target))
                base_prev = base
                tones = [base + iv for iv in ivs]
                if pat == "alberti":
                    seq = [tones[0], tones[2], tones[1], tones[2]]
                elif pat == "broken_wide":
                    seq = [tones[0], tones[2], tones[1] + 12, tones[2]]
                else:
                    seq = tones + [base + 12] + list(reversed(tones[1:]))
                seq = [p if p <= hi else p - 12 for p in seq]
                k = 0
                for t in range(x, y, step):
                    if not self.free(pi, t, t + step, staff):
                        continue
                    out.append(
                        ANote(
                            pitch=seq[k % len(seq)],
                            start=t,
                            dur=min(step, y - t),
                            vel=self.vel(t, -12),
                            op="generated_texture",
                            generator=f"harmony.{pat}",
                            staff=staff,
                            layer="harmony",
                        )
                    )
                    k += 1
        self.parts[pi].notes += out

    def _log_harmony_uncovered(self, s0: int, e0: int, reason: str) -> None:
        for n in self.harm_src:
            if s0 <= n.start < e0:
                self.log(n.id, "harmony", "dropped", reason, tick=n.start, before=n.pitch)

    # ------------------------------------------------------------------ post-processing
    def apply_rests(self) -> None:
        for s in self.specs:
            if not s.rest_measures:
                continue
            keep, cut = [], 0
            for n in self.parts[s.index].notes:
                m0, m1 = n.start // self.mt, (n.end - 1) // self.mt
                if any(m in s.rest_measures for m in range(m0, m1 + 1)):
                    # truncate at the first resting measure when the note starts before it
                    first_rest = next(m for m in range(m0, m1 + 1) if m in s.rest_measures)
                    if first_rest > m0:
                        n.dur = first_rest * self.mt - n.start
                        keep.append(n)
                    cut += 1
                    continue
                keep.append(n)
            self.parts[s.index].notes = keep
            if cut:
                self.log(
                    None,
                    "harmony",
                    "dropped",
                    f"사용자 쉼 제약(마디 {sorted(m + 1 for m in s.rest_measures)[0]}–"
                    f"{sorted(m + 1 for m in s.rest_measures)[-1]})으로 {cut}음 제거/단축",
                    s.index,
                )

    def simplify_rhythm(self) -> None:
        """Difficulty: notes shorter than the member's shortest value, or too dense passages, are merged."""
        for s in self.specs:
            part = self.parts[s.index]
            grid = max(GRID, s.min_dur)
            by_staff: dict[tuple[int, str], list[ANote]] = defaultdict(list)
            for n in part.notes:
                by_staff[(n.staff, n.layer if n.layer in ("melody", "bass", "counter") else "harmony")].append(n)
            new: list[ANote] = []
            for (_, layer), notes in by_staff.items():
                new += self._simplify_group(notes, grid, s, layer)
            part.notes = sorted(new, key=lambda n: (n.start, n.pitch))

    def _simplify_group(self, notes: list[ANote], grid: int, s: MemberSpec, layer: str) -> list[ANote]:
        groups: dict[int, list[ANote]] = defaultdict(list)
        for n in notes:
            groups[n.start].append(n)
        starts = sorted(groups)
        # measures that exceed the notes-per-second limit get a doubled grid
        per_m: dict[int, int] = defaultdict(int)
        for t in starts:
            per_m[t // self.mt] += 1
        msec = self.mt * self.spt
        coarse = {m for m, k in per_m.items() if k / msec > s.max_nps}
        if layer == "melody" and self.st.is_preservation:
            # priority 1 (melody) outranks the density limit in preservation mode: keep every melody pitch
            # (the minimum-value grid still applies) and let validation report FAST_PASSAGE instead
            coarse = set()
        out: list[list[ANote]] = []
        line = layer in ("melody", "bass", "counter")
        for i, t in enumerate(starts):
            g = grid * 2 if (t // self.mt) in coarse else grid
            grp = groups[t]
            if t % g != 0 or min(n.dur for n in grp) < g:
                prev = out[-1] if out else None
                if t % g != 0 and line:
                    # rework before deleting: move an off-grid line note to a free grid slot (pitch kept)
                    down, up = (t // g) * g, (t // g + 1) * g
                    nxt = starts[i + 1] if i + 1 < len(starts) else None
                    slot = down if (prev is None or prev[0].start < down) else (up if nxt is None or nxt > up else None)
                    if slot is not None:
                        for n in grp:
                            n.dur = max(g, n.end - slot)
                            n.start = slot
                            n.op = "simplified" if n.op in ("copy", "transposed", "octave_shift") else n.op
                            if n.src:
                                self.log(n.src[0], layer, "simplified",
                                         f"난이도({s.difficulty}) 리듬 단순화: 격자 밖 음을 이동(음높이 유지)",
                                         s.index, slot, n.pitch, n.pitch)  # fmt: skip
                        if out and out[-1][0].start == slot:
                            out[-1] += grp
                        else:
                            out.append(grp)
                        continue
                if t % g != 0 and prev and prev[0].end >= t:
                    for n in grp:  # merged into the previous (on-grid) event
                        if n.src or layer == "melody":
                            lost = all(n.pitch != pn.pitch for pn in prev)
                            self.log(
                                n.src[0] if n.src else None,
                                layer,
                                "dropped" if lost else "simplified",
                                f"난이도({s.difficulty}) 최소 음가/밀도 초과 → 앞 음에 병합"
                                + (" (이 음높이는 더 이상 연주되지 않음)" if lost else ""),
                                s.index,
                                t,
                                n.pitch,
                                prev[0].pitch,
                            )
                    for pn in prev:
                        pn.dur = max(pn.dur, max(n.end for n in grp) - pn.start)
                    continue
                if t % g != 0:
                    nt = (t // g) * g if not out or out[-1][0].start < (t // g) * g else (t // g + 1) * g
                    for n in grp:
                        n.dur = max(g, n.end - nt)
                        n.start = nt
                        n.op = "simplified" if n.op in ("copy", "transposed", "octave_shift") else n.op
                for n in grp:
                    if n.dur < g:
                        n.dur = g
                        if n.op in ("copy", "transposed"):
                            n.op = "simplified"
            if out and out[-1][0].start == grp[0].start:
                out[-1] += grp
            else:
                out.append(grp)
        flat: list[ANote] = []
        for i, grp in enumerate(out):
            nxt = out[i + 1][0].start if i + 1 < len(out) else None
            for n in grp:
                if nxt is not None and n.end > nxt and layer in ("melody", "bass", "counter"):
                    n.dur = max(GRID, nxt - n.start)
                flat.append(n)
        return flat

    def run(self) -> ArrangedScore:
        mel = list(self.src.melody)
        self.place_line(mel, "melody")
        self.realize_bass()
        self.realize_counter_and_doubling()
        self.realize_harmony()
        self.apply_rests()
        self.simplify_rhythm()
        self.classify_harmony_sources()
        self.classify_arpeggio_bass()
        for p in self.parts:
            p.notes.sort(key=lambda n: (n.start, n.staff, n.pitch))
        bpm = self.st.target_bpm if (not self.st.tempo_preserve and self.st.target_bpm) else self.src.bpm
        return ArrangedScore(self.src, self.parts, self.changes, transpose=self.t, tempo_bpm=bpm)

    def classify_arpeggio_bass(self) -> None:
        if not self.arp_bass_secs:
            return
        for n in self.src.bass:
            if self.sec_of_measure[min(self.src.n_measures - 1, n.start // self.mt)] not in self.arp_bass_secs:
                continue
            pc = (n.pitch + self.t) % 12
            hit = next(
                (
                    x
                    for p in self.parts
                    for x in p.notes
                    if x.staff == 2 and x.start <= n.start < x.end + GRID and x.pitch % 12 == pc
                ),
                None,
            )
            self.log(
                n.id,
                "bass",
                "simplified" if hit else "merged",
                "왼손 분산화음 패턴으로 재구성" + ("" if hit else " — 코드 근음 중심"),
                tick=n.start,
                before=n.pitch + self.t,
                after=hit.pitch if hit else None,
            )

    def classify_harmony_sources(self) -> None:
        """Change history for every original harmony note: kept / octave-shifted / merged / revoiced / dropped."""
        sounding: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
        for p in self.parts:
            for n in p.notes:
                for m in range(n.start // self.mt, (n.end - 1) // self.mt + 1):
                    sounding[m].append((n.start, n.end, n.pitch))
        pres = self.st.is_preservation
        for hn in self.harm_src:
            m = hn.start // self.mt
            near = [
                x for x in sounding.get(m, []) + sounding.get(m - 1, []) if x[0] <= hn.start + GRID and x[1] > hn.start
            ]
            onset = [x for x in near if abs(x[0] - hn.start) <= GRID]
            if any(x[2] == hn.pitch for x in onset):
                self.log(hn.id, "harmony", "kept", "원음 유지", tick=hn.start, before=hn.pitch, after=hn.pitch)
            elif any(x[2] % 12 == hn.pitch % 12 for x in onset):
                q = next(x[2] for x in onset if x[2] % 12 == hn.pitch % 12)
                self.log(
                    hn.id,
                    "harmony",
                    "octave_shifted" if pres else "revoiced",
                    "성부 배치(음역·성부진행)로 옥타브 변경" if pres else "스타일 텍스처로 재배치(같은 음이름 유지)",
                    tick=hn.start,
                    before=hn.pitch,
                    after=q,
                )
            elif any(x[2] % 12 == hn.pitch % 12 for x in near):
                self.log(
                    hn.id, "harmony", "merged", "지속음/패턴 안에 같은 음이름으로 흡수", tick=hn.start, before=hn.pitch
                )
            else:
                self.log(
                    hn.id,
                    "harmony",
                    "dropped",
                    "동시에 낼 수 있는 성부 수 부족 — 우선순위(3음·7음 > 근음 > 5음)에서 밀림"
                    if pres
                    else "스타일 텍스처에서 생략(코드톤 우선순위 밖)",
                    tick=hn.start,
                    before=hn.pitch,
                )


def realize(src: SourceScore, specs: list[MemberSpec], st: ArrangeSettings, plan: ArrangementPlan) -> ArrangedScore:
    return Realizer(src, specs, st, plan).run()
