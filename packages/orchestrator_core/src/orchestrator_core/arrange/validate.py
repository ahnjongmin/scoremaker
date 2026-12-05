"""Validation of an arranged score against the instrument DB rules (docs/INSTRUMENT_DATABASE.md §6), with auto-fix.

Errors are fixed automatically when a musical fix exists (octave shift, dropping a doubled inner harmony note,
inserting a breath); the fix is logged in the change history. What remains is reported, never hidden.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from .constraints import MemberSpec
from .score import TPB, ANote, ArrangedScore, ChangeEntry

Severity = Literal["error", "warning", "info"]


@dataclass
class Issue:
    rule: str
    severity: Severity
    part: str
    measure: int | None
    message: str
    auto_fixed: bool = False


@dataclass
class ValidationReport:
    issues: list[Issue] = field(default_factory=list)
    fixes: int = 0

    def add(self, rule: str, sev: Severity, part: str, measure: int | None, msg: str, fixed: bool = False) -> None:
        self.issues.append(Issue(rule, sev, part, measure, msg, fixed))

    def counts(self) -> dict[str, int]:
        c: dict[str, int] = defaultdict(int)
        for i in self.issues:
            c[("fixed_" if i.auto_fixed else "") + i.severity] += 1
        return dict(c)

    def by_rule(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for i in self.issues:
            out[i.rule]["fixed" if i.auto_fixed else i.severity] += 1
        return {k: dict(v) for k, v in out.items()}

    def to_json(self, limit: int = 400) -> dict[str, Any]:
        unresolved = [i for i in self.issues if not i.auto_fixed]
        fixed = [i for i in self.issues if i.auto_fixed]
        return {
            "counts": self.counts(),
            "by_rule": self.by_rule(),
            "auto_fixes": self.fixes,
            "issues": [asdict(i) for i in (unresolved + fixed)[:limit]],
            "truncated": max(0, len(self.issues) - limit),
        }


def _sounding_groups(notes: list[ANote]) -> list[tuple[int, list[ANote]]]:
    """For every onset, the notes sounding at that tick (same part)."""
    starts = sorted({n.start for n in notes})
    srt = sorted(notes, key=lambda n: n.start)
    out = []
    j = 0
    active: list[ANote] = []
    for t in starts:
        while j < len(srt) and srt[j].start <= t:
            active.append(srt[j])
            j += 1
        active = [n for n in active if n.end > t]
        out.append((t, list(active)))
    return out


PROTECTED = {"melody", "bass"}


class Validator:
    def __init__(self, score: ArrangedScore, specs: list[MemberSpec]) -> None:
        self.score, self.specs = score, specs
        self.mt = score.source.measure_ticks
        self.spt = 60.0 / (score.tempo_bpm or score.source.bpm) / TPB
        self.rep = ValidationReport()

    def _log(self, part: int, n: ANote, action: str, reason: str, after: int | None = None) -> None:
        self.score.changes.append(
            ChangeEntry(
                source_id=n.src[0] if n.src else None,
                layer=n.layer or "harmony",
                action=action,  # type: ignore[arg-type]
                reason=reason,
                part=self.specs[part].label,
                measure=n.start // self.mt + 1,
                pitch_before=n.pitch,
                pitch_after=after,
            )
        )

    def run(self, fix: bool = True) -> ValidationReport:
        for s in self.specs:
            self._part(s, fix)
        self._ensemble()
        return self.rep

    def _part(self, s: MemberSpec, fix: bool) -> None:
        part = self.score.parts[s.index]
        lab = s.label
        # RANGE_ABSOLUTE / RANGE_COMFORT
        keep: list[ANote] = []
        for n in part.notes:
            m = n.start // self.mt + 1
            if not (s.lo <= n.pitch <= s.hi):
                alts = [q for q in (n.pitch + 12, n.pitch - 12, n.pitch + 24, n.pitch - 24) if s.lo <= q <= s.hi]
                if fix and alts:
                    q = min(alts, key=lambda q: abs(q - n.pitch))
                    self._log(s.index, n, "auto_fixed", "RANGE_ABSOLUTE: 음역 밖 → 옥타브 이동", q)
                    n.pitch, n.op = q, "auto_fix"
                    self.rep.add("RANGE_ABSOLUTE", "error", lab, m, "음역 밖 음 → 옥타브 이동", True)
                    self.rep.fixes += 1
                elif fix and n.layer not in PROTECTED:
                    self._log(s.index, n, "dropped", "RANGE_ABSOLUTE: 옥타브 이동으로도 음역에 들어가지 않는 화성음")
                    self.rep.add("RANGE_ABSOLUTE", "error", lab, m, "음역 밖 화성음 제거", True)
                    self.rep.fixes += 1
                    continue
                else:
                    self.rep.add("RANGE_ABSOLUTE", "error", lab, m, f"음역 밖 음 {n.pitch}")
            elif not (s.comfort_lo <= n.pitch <= s.comfort_hi):
                self.rep.add("RANGE_COMFORT", "warning", lab, m, f"편안한 음역 밖 ({n.pitch})")
            keep.append(n)
        part.notes = keep
        # POLYPHONY_MAX / PIANO_SPAN / DOUBLE_STOP_INVALID
        for staff in sorted({n.staff for n in part.notes}):
            notes = [n for n in part.notes if n.staff == staff]
            removed: set[str] = set()
            for t, active in _sounding_groups(notes):
                active = [n for n in active if n.id not in removed]
                cap = (
                    s.poly if not s.is_keyboard else max(1, min(5, s.poly - s.poly // 2 if staff == 2 else s.poly // 2))
                )
                if s.is_keyboard and len({n.staff for n in part.notes}) == 1:
                    cap = s.poly
                while len(active) > cap:
                    victim = self._victim(active)
                    if victim is None or not fix:
                        self.rep.add("POLYPHONY_MAX", "error", lab, t // self.mt + 1, f"동시음 {len(active)} > {cap}")
                        break
                    self._drop(s, victim, removed, active, "POLYPHONY_MAX: 동시음 수 초과 → 내성 화성음 제거")
                if s.is_keyboard and s.hand_span and len(active) > 1:
                    while len(active) > 1 and max(n.pitch for n in active) - min(n.pitch for n in active) > s.hand_span:
                        victim = self._victim(active)
                        if victim is None or not fix:
                            self.rep.add("PIANO_SPAN", "error", lab, t // self.mt + 1, "손 뻗기 범위 초과")
                            break
                        self._drop(
                            s, victim, removed, active, f"PIANO_SPAN: 손 범위({s.hand_span}반음) 초과 → 화성음 제거"
                        )
                if s.family == "strings_bowed" and len(active) == 2 and s.open_strings:
                    lo_n, hi_n = sorted(active, key=lambda n: n.pitch)
                    bad = hi_n.pitch < s.open_strings[1] or hi_n.pitch - lo_n.pitch > 12 or hi_n.pitch == lo_n.pitch
                    if bad:
                        victim = self._victim(active)
                        if victim is not None and fix:
                            self._drop(
                                s,
                                victim,
                                removed,
                                active,
                                "DOUBLE_STOP_INVALID: 같은 현/너무 넓은 더블스톱 → 한 음 제거",
                            )
                        else:
                            self.rep.add("DOUBLE_STOP_INVALID", "error", lab, t // self.mt + 1, "연주 불가 더블스톱")
            if removed:
                part.notes = [n for n in part.notes if n.id not in removed]
        # FAST_PASSAGE (after the engine's rhythm simplification this should be empty)
        per_m: dict[int, int] = defaultdict(int)
        for t in {n.start for n in part.notes}:
            per_m[t // self.mt] += 1
        msec = self.mt * self.spt
        for m, k in per_m.items():
            if k / msec > s.max_nps * 1.001:
                self.rep.add("FAST_PASSAGE", "warning", lab, m + 1, f"초당 {k / msec:.1f}음 > 한계 {s.max_nps}")
        short = [n for n in part.notes if n.dur < s.min_dur]
        for n in short[:50]:
            self.rep.add(
                "FAST_PASSAGE", "warning", lab, n.start // self.mt + 1, f"최소 음가보다 짧은 음 ({n.dur} ticks)"
            )
        # LEAP_EXCESSIVE on line layers (bass is fixed by octave; melody leaps of the original are only reported)
        for layer in ("melody", "bass", "counter"):
            line = sorted((n for n in part.notes if n.layer == layer), key=lambda n: n.start)
            for a, b in zip(line, line[1:], strict=False):
                leap = abs(b.pitch - a.pitch)
                if leap <= s.max_leap:
                    continue
                if fix and layer == "bass":
                    q = b.pitch - 12 if b.pitch > a.pitch else b.pitch + 12
                    if s.lo <= q <= s.hi and abs(q - a.pitch) < leap:
                        self._log(s.index, b, "auto_fixed", "LEAP_EXCESSIVE: 베이스 도약 → 옥타브 조정", q)
                        b.pitch, b.op = q, "auto_fix"
                        self.rep.add("LEAP_EXCESSIVE", "warning", lab, b.start // self.mt + 1, f"{leap}반음 도약", True)
                        self.rep.fixes += 1
                        continue
                self.rep.add("LEAP_EXCESSIVE", "warning", lab, b.start // self.mt + 1, f"{leap}반음 도약 (원곡 선율)")
        # BREATH_REQUIRED
        if s.breath_s:
            self._breath(s, fix)
        # REST constraint
        for n in part.notes:
            if any(m in s.rest_measures for m in range(n.start // self.mt, (n.end - 1) // self.mt + 1)):
                self.rep.add("REST_CONSTRAINT", "error", lab, n.start // self.mt + 1, "쉼 지정 마디에 음이 있음")

    def _victim(self, active: list[ANote]) -> ANote | None:
        cands = [n for n in active if n.layer not in PROTECTED]
        if not cands:
            return None
        # drop a doubled pitch class first, else the inner-most harmony note
        pcs: dict[int, int] = defaultdict(int)
        for n in active:
            pcs[n.pitch % 12] += 1
        dbl = [n for n in cands if pcs[n.pitch % 12] > 1]
        pool = dbl or cands
        lo, hi = min(n.pitch for n in active), max(n.pitch for n in active)
        return min(pool, key=lambda n: min(n.pitch - lo, hi - n.pitch))

    def _drop(self, s: MemberSpec, victim: ANote, removed: set[str], active: list[ANote], reason: str) -> None:
        removed.add(victim.id)
        active.remove(victim)
        self._log(s.index, victim, "dropped", reason)
        rule = reason.split(":")[0]
        self.rep.add(rule, "error", s.label, victim.start // self.mt + 1, reason.split(": ", 1)[-1], True)
        self.rep.fixes += 1

    def _breath(self, s: MemberSpec, fix: bool) -> None:
        part = self.score.parts[s.index]
        line = sorted(part.notes, key=lambda n: n.start)
        if not line:
            return
        limit = int(s.breath_s / self.spt)  # type: ignore[operator]
        run_start = line[0].start
        for i in range(1, len(line) + 1):
            prev = line[i - 1]
            gap = (line[i].start - prev.end) if i < len(line) else 10**9
            if gap >= s.breath_gap:
                if prev.end - run_start > limit:
                    seg = [n for n in line[:i] if n.start >= run_start]
                    fixed = False
                    if fix:
                        # breathe after the longest note in the second half of the phrase
                        half = [n for n in seg if n.start >= run_start + (prev.end - run_start) // 3]
                        cand = max(half or seg, key=lambda n: n.dur)
                        if cand.dur >= 2 * s.breath_gap and cand is not seg[-1]:
                            self._log(
                                s.index, cand, "auto_fixed", "BREATH_REQUIRED: 긴 프레이즈 → 숨 쉴 자리(음 길이 단축)"
                            )
                            cand.dur -= s.breath_gap
                            cand.op = "auto_fix"
                            self.rep.fixes += 1
                            fixed = True
                    self.rep.add(
                        "BREATH_REQUIRED",
                        "warning",
                        s.label,
                        run_start // self.mt + 1,
                        f"{(prev.end - run_start) * self.spt:.1f}s 동안 쉼 없음 (한계 {s.breath_s}s)",
                        fixed,
                    )
                if i < len(line):
                    run_start = line[i].start

    def _ensemble(self) -> None:
        mel = sorted(
            ((n, i) for i, p in enumerate(self.score.parts) for n in p.notes if n.layer == "melody"),
            key=lambda x: x[0].start,
        )
        bas = sorted(
            ((n, i) for i, p in enumerate(self.score.parts) for n in p.notes if n.layer == "bass"),
            key=lambda x: x[0].start,
        )
        mel_at = {n.start: n for n, _ in mel}
        crossing = 0
        unison = 0
        for p in self.score.parts:
            for n in p.notes:
                if n.layer in ("harmony", "counter"):
                    m = mel_at.get(n.start)
                    if m is not None and n.pitch > m.pitch:
                        crossing += 1
                    if m is not None and n.pitch == m.pitch:
                        unison += 1
        if crossing:
            self.rep.add("VOICE_CROSSING", "info", "ensemble", None, f"반주음이 멜로디보다 높은 경우 {crossing}회")
        if unison:
            self.rep.add("UNISON_COLLISION", "info", "ensemble", None, f"반주음이 멜로디와 같은 음 {unison}회")
        # parallel perfect intervals between melody and bass at shared onsets
        b_at = {n.start: n for n, _ in bas}
        shared = [(mel_at[t], b_at[t]) for t in sorted(set(mel_at) & set(b_at))]
        par = 0
        for (m1, b1), (m2, b2) in zip(shared, shared[1:], strict=False):
            i1, i2 = (m1.pitch - b1.pitch) % 12, (m2.pitch - b2.pitch) % 12
            if i1 == i2 and i1 in (0, 7) and m1.pitch != m2.pitch and b1.pitch != b2.pitch:
                par += 1
        if par:
            self.rep.add("PARALLEL_PERFECT", "info", "ensemble", None, f"멜로디-베이스 병행 완전음정 {par}회")


def validate(score: ArrangedScore, specs: list[MemberSpec], fix: bool = True) -> ValidationReport:
    return Validator(score, specs).run(fix=fix)
