"""Strategy layer: decides roles, style patterns, countermelody direction, harmonic-change direction, key.

The Phase 3 spec assigns these decisions to an LLM. The Claude API is not approved (DECISIONS D-006), so the
decisions are made by ``RuleStrategy`` — deterministic, explainable rules — behind the ``StrategyProvider``
interface, and every plan is recorded with ``plan_source="rules"``. A local or approved LLM provider can later
implement the same interface and emit the same ``ArrangementPlan`` schema; the note-generating algorithms do not
change.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from .constraints import MemberSpec
from .plan import ArrangementPlan, Assignment, Dynamics, GlobalPlan, Pattern, PlanRole, SectionPlan, TargetKey
from .score import SourceScore
from .theory import key_fifths, key_name, parse_pc

Mode = Literal["preservation", "preservation_skeleton", "rearrangement"]


@dataclass
class ArrangeSettings:
    mode: Mode = "rearrangement"
    style: str = "classical_chamber"
    difficulty: str = "intermediate"
    fidelity: int = 70
    key_preserve: bool = True
    key_target: str | None = None
    tempo_preserve: bool = True
    target_bpm: float | None = None
    constraints: list[dict[str, Any]] = field(default_factory=list)
    seed: int = 0
    plan_override: dict[str, Any] | None = None  # user-edited plan (re-run with edits)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ArrangeSettings:
        key = d.get("key") or {}
        tempo = d.get("tempo") or {}
        return cls(
            mode=d.get("mode", "rearrangement"),
            style=d.get("style", "classical_chamber"),
            difficulty=d.get("difficulty", "intermediate"),
            fidelity=int(d.get("fidelity", 70)),
            key_preserve=bool(key.get("preserve", True)),
            key_target=key.get("target"),
            tempo_preserve=bool(tempo.get("preserve", True)),
            target_bpm=tempo.get("target_bpm"),
            constraints=list(d.get("constraints") or []),
            seed=int(d.get("seed", 0)),
            plan_override=d.get("plan_override"),
        )

    @property
    def is_preservation(self) -> bool:
        return self.mode in ("preservation", "preservation_skeleton")


class StrategyProvider(Protocol):
    name: str
    plan_source: Literal["llm", "rules", "llm+rules"]

    def plans(
        self, src: SourceScore, specs: list[MemberSpec], st: ArrangeSettings, k: int
    ) -> list[ArrangementPlan]: ...


# ------------------------------------------------------------------ style palettes (rearrangement)
# per style: pattern by energy level (0 = sparse intro/outro, 1 = verse, 2 = chorus)
PALETTE: dict[str, dict[str, tuple[Pattern, Pattern, Pattern]]] = {
    "classical_chamber": {
        "harm": ("sustain", "half_notes", "repeated_eighths"),
        "kb": ("sustain", "alberti", "alberti"),
        "bass": ("root_whole", "root_half", "root_fifth"),
        "gtr": ("strum_ballad", "arpeggio_up", "arpeggio_up"),
    },
    "romantic": {
        "harm": ("sustain", "sustain", "repeated_eighths"),
        "kb": ("arpeggio_up", "broken_wide", "broken_wide"),
        "bass": ("root_whole", "root_half", "root_half"),
        "gtr": ("arpeggio_up", "arpeggio_up", "strum_ballad"),
    },
    "baroque": {
        "harm": ("half_notes", "repeated_eighths", "repeated_eighths"),
        "kb": ("half_notes", "repeated_quarters", "alberti"),
        "bass": ("root_half", "walking", "walking"),
        "gtr": ("arpeggio_up", "arpeggio_up", "strum_quarters"),
    },
    "pop_ballad": {
        "harm": ("sustain", "sustain", "half_notes"),
        "kb": ("arpeggio_up", "arpeggio_up", "repeated_eighths"),
        "bass": ("root_whole", "root_half", "root_eighths"),
        "gtr": ("strum_ballad", "strum_ballad", "strum_quarters"),
    },
    "film": {
        "harm": ("sustain", "sustain", "repeated_eighths"),
        "kb": ("sustain", "broken_wide", "broken_wide"),
        "bass": ("root_whole", "root_whole", "root_half"),
        "gtr": ("arpeggio_up", "arpeggio_up", "strum_ballad"),
    },
    "minimal": {
        "harm": ("repeated_eighths", "repeated_eighths", "repeated_eighths"),
        "kb": ("repeated_eighths", "arpeggio_up", "arpeggio_up"),
        "bass": ("root_whole", "root_whole", "root_half"),
        "gtr": ("arpeggio_up", "arpeggio_up", "arpeggio_up"),
    },
    "jazz_light": {
        "harm": ("sustain", "offbeat_comp", "offbeat_comp"),
        "kb": ("offbeat_comp", "offbeat_comp", "offbeat_comp"),
        "bass": ("root_half", "walking", "walking"),
        "gtr": ("offbeat_comp", "offbeat_comp", "strum_quarters"),
    },
}
STYLE_DENSITY = {
    "classical_chamber": 0.55,
    "romantic": 0.65,
    "baroque": 0.7,
    "pop_ballad": 0.5,
    "film": 0.6,
    "minimal": 0.6,
    "jazz_light": 0.55,
}
COUNTER_STYLES = {"baroque", "romantic", "film", "classical_chamber"}
MELODY_FAMILY_BONUS = {
    "voice": 0.25,
    "woodwind": 0.12,
    "strings_bowed": 0.1,
    "brass": 0.08,
    "plucked": -0.1,
    "keyboard": -0.12,
}
SIMPLE_FIFTHS = 4  # amateurs: avoid keys with more than 4 sharps/flats when choosing a key automatically


def _fit(pitches: list[int], s: MemberSpec, shift: int) -> tuple[float, float]:
    """(fraction in comfortable range, fraction in absolute range) after a whole-octave shift."""
    if not pitches:
        return 0.0, 0.0
    c = sum(1 for p in pitches if s.comfort_lo <= p + shift <= s.comfort_hi)
    a = sum(1 for p in pitches if s.lo <= p + shift <= s.hi)
    return c / len(pitches), a / len(pitches)


def best_octave(pitches: list[int], s: MemberSpec, prefer: int = 0) -> tuple[int, float]:
    best = (0, -1e9)
    for k in (-3, -2, -1, 0, 1, 2, 3):
        c, a = _fit(pitches, s, 12 * k)
        if not pitches:
            return 0, 0.0
        mean = sum(pitches) / len(pitches) + 12 * k
        sc = c + 0.5 * a - 0.02 * abs(mean - s.center) / 12 - 0.05 * abs(k - prefer)
        if sc > best[1]:
            best = (12 * k, sc)
    return best


def melody_score(s: MemberSpec, pitches: list[int]) -> float:
    if s.locked_role:
        return 10.0 if s.locked_role == "melody" else -10.0
    _, fit = best_octave(pitches, s)
    sc = fit + MELODY_FAMILY_BONUS.get(s.family, 0.0)
    sc += 0.3 if "melody" in s.roles_suitable else -1.0
    if s.preferred_role == "melody":
        sc += 0.6 if s.role_explicit else 0.15
    elif s.role_explicit:
        sc -= 0.4  # the user asked this member for something else
    return round(sc, 4)


def bass_score(s: MemberSpec, pitches: list[int]) -> float:
    if s.locked_role:
        return 10.0 if s.locked_role == "bass" else -10.0
    if not pitches:
        pitches = [40]
    best = -1e9
    for k in (-1, 0, 1):
        c, a = _fit(pitches, s, 12 * k)
        best = max(best, c + 0.5 * a - 0.25 * abs(k))
    sc = best + (0.3 if "bass" in s.roles_suitable else -0.8) + (0.3 if s.lo <= 43 else 0.0)
    sc -= 0.2 if s.is_keyboard else 0.0  # a dedicated bass instrument is preferred over piano left hand
    if s.preferred_role == "bass":
        sc += 0.6 if s.role_explicit else 0.15
    elif s.role_explicit:
        sc -= 0.4
    return round(sc, 4)


def section_energy(src: SourceScore) -> list[int]:
    out = []
    mt = src.measure_ticks
    dens = []
    for s in src.sections:
        a, b = s.start_measure * mt, (s.end_measure + 1) * mt
        n = sum(1 for x in src.all_notes() if a <= x.start < b)
        dens.append(n / max(1, s.end_measure - s.start_measure + 1))
    ranked = sorted(dens)
    if len(src.sections) <= 1:
        return [1] * len(src.sections)
    for i, s in enumerate(src.sections):
        fn = s.function
        short = (s.end_measure - s.start_measure + 1) <= max(2, src.n_measures // 4)
        if fn in ("intro", "outro") and short:
            e = 0
        elif fn in ("chorus", "bridge"):
            e = 2
        elif fn in ("verse", "prechorus"):
            e = 1
        else:
            pos = ranked.index(dens[i]) / max(1, len(ranked) - 1)
            e = 2 if pos >= 0.67 else (0 if pos < 0.2 and short and i in (0, len(src.sections) - 1) else 1)
        out.append(e)
    return out


def choose_transpose(src: SourceScore, specs: list[MemberSpec], st: ArrangeSettings) -> tuple[int, str]:
    if st.key_target:
        tonic, _, _mode = st.key_target.partition(" ")
        t = (parse_pc(tonic) - src.key_tonic) % 12
        t = t - 12 if t > 6 else t
        return t, f"사용자 지정 조성 {st.key_target} (이조 {t:+d})"
    if st.key_preserve:
        return 0, "원곡 조성 유지"
    pitches = [n.pitch for n in src.melody]
    best = (0, -1e9)
    for t in range(-5, 7):
        fit = max((melody_score(s, [p + t for p in pitches]) for s in specs), default=0.0)
        fifths = abs(key_fifths((src.key_tonic + t) % 12, src.key_mode))
        sc = fit - 0.01 * abs(t) - (0.05 * (fifths - SIMPLE_FIFTHS) if fifths > SIMPLE_FIFTHS else 0.0)
        if sc > best[1]:
            best = (t, sc)
    t = best[0]
    return (
        t,
        f"자동 조성 추천: {key_name((src.key_tonic + t) % 12, src.key_mode)} (이조 {t:+d}, 멜로디 음역 적합도 기준)",
    )


class RuleStrategy:
    name = "rule-strategy"
    version = "1.0.0"
    plan_source: Literal["llm", "rules", "llm+rules"] = "rules"

    def plans(
        self, src: SourceScore, specs: list[MemberSpec], st: ArrangeSettings, k: int = 3
    ) -> list[ArrangementPlan]:
        transpose, key_reason = choose_transpose(src, specs, st)
        mel = [n.pitch + transpose for n in src.melody]
        bas = [n.pitch + transpose for n in src.bass]
        hi_c, lo_c = max(s.center for s in specs), min(s.center for s in specs)

        def mscore(s: MemberSpec) -> float:  # the melody normally sits in the top voice of the texture
            top = (s.center - lo_c) / (hi_c - lo_c) if hi_c > lo_c else 0.0
            return melody_score(s, mel) + 0.2 * top

        m_rank = sorted(specs, key=lambda s: -mscore(s))
        variants: list[tuple[str, MemberSpec, MemberSpec | None]] = []
        b_main = self._pick_bass(specs, m_rank[0], bas)
        variants.append(("default", m_rank[0], b_main))
        if len(m_rank) > 1 and mscore(m_rank[1]) > mscore(m_rank[0]) - 0.35 and not m_rank[0].locked_role:
            variants.append(("alt_melody", m_rank[1], self._pick_bass(specs, m_rank[1], bas)))
        alt_b = self._pick_bass(specs, m_rank[0], bas, exclude={b_main.index} if b_main else set())
        if alt_b is not None and b_main is not None and alt_b.index != b_main.index and not b_main.locked_role:
            variants.append(("alt_bass", m_rank[0], alt_b))
        plans = [
            self._build(src, specs, st, transpose, key_reason, name, m, b, m_rank, mel, bas, alt_texture=False)
            for name, m, b in variants
        ]
        if not st.is_preservation:
            plans.append(
                self._build(
                    src,
                    specs,
                    st,
                    transpose,
                    key_reason,
                    "alt_texture",
                    m_rank[0],
                    b_main,
                    m_rank,
                    mel,
                    bas,
                    alt_texture=True,
                )
            )
        return plans[: max(1, k + (0 if st.is_preservation else 1))]

    @staticmethod
    def _pick_bass(
        specs: list[MemberSpec], melody: MemberSpec, bas: list[int], exclude: set[int] | None = None
    ) -> MemberSpec | None:
        cands = [s for s in specs if s.index != melody.index and s.index not in (exclude or set())]
        if not cands:
            return melody if melody.is_keyboard or melody.poly >= 3 else None
        best = max(cands, key=lambda s: bass_score(s, bas))
        if bass_score(best, bas) < 0.3:
            return melody if melody.is_keyboard else None
        return best

    def _build(
        self,
        src: SourceScore,
        specs: list[MemberSpec],
        st: ArrangeSettings,
        transpose: int,
        key_reason: str,
        variant: str,
        mel_s: MemberSpec,
        bass_s: MemberSpec | None,
        m_rank: list[MemberSpec],
        mel: list[int],
        bas: list[int],
        alt_texture: bool,
    ) -> ArrangementPlan:
        energy = section_energy(src)
        pal = PALETTE.get(st.style, PALETTE["classical_chamber"])
        f = st.fidelity
        rationale = [
            key_reason,
            f"멜로디: {mel_s.label} (멜로디 음역 적합도·역할 적합성 점수 {melody_score(mel_s, mel):.2f})",
        ]
        if bass_s is not None:
            rationale.append(
                f"베이스: {bass_s.label}"
                + (" (왼손)" if bass_s.is_keyboard else "")
                + f" (점수 {bass_score(bass_s, bas):.2f})"
            )
        else:
            rationale.append("베이스를 맡을 수 있는 악기가 없음 → 화성 최저성부가 근음을 우선 담당")
        free = [s for s in specs if s.index not in (mel_s.index, bass_s.index if bass_s else -1)]
        counter_s: MemberSpec | None = None
        want_counter = (not st.is_preservation) and (f < 80 or st.style in COUNTER_STYLES and f < 90)
        if want_counter:
            cands = [
                s
                for s in free
                if "countermelody" in s.roles_suitable
                and not s.locked_role
                and (s.preferred_role == "countermelody" or not s.role_explicit)
                and (s.preferred_role == "countermelody" or not (s.is_keyboard or s.poly >= 3))
            ]
            # a mid-register line instrument sounds best against the melody; keep >= 1 harmony part when possible
            if cands and (len(free) >= 2 or not any(s.is_keyboard for s in specs)):
                counter_s = min(
                    cands, key=lambda s: (s.preferred_role != "countermelody", s.is_keyboard, abs(s.center - 62))
                )
                rationale.append(f"대선율: {counter_s.label} (후렴/고에너지 구간)")
        backups = [str(s.index) for s in m_rank if s.index != mel_s.index and "melody" in s.roles_suitable][:2]
        sections: list[SectionPlan] = []
        seen_labels: dict[str, int] = {}
        for i, sec in enumerate(src.sections):
            e = energy[i]
            if alt_texture:
                e = min(2, e + 1) if e < 2 else 1
            occurrence = seen_labels.get(sec.label, 0)
            seen_labels[sec.label] = occurrence + 1
            dyn: Dynamics = ("p", "mf", "f")[e] if not st.is_preservation else "mf"
            if sec.function == "intro":
                dyn = "mp" if st.is_preservation else "p"
            sec_mel = mel_s
            # melody hand-off on repeated sections (low fidelity re-arrangement): variety without changing pitches
            if not st.is_preservation and f < 50 and occurrence >= 1 and len(m_rank) > 1:
                alt = next(
                    (
                        s
                        for s in m_rank[1:]
                        if s.index != (bass_s.index if bass_s else -1)
                        and not s.locked_role
                        and melody_score(s, mel) > 0.6
                    ),
                    None,
                )
                if alt is not None:
                    sec_mel = alt
            assigns: list[Assignment] = []
            for s in specs:
                assigns.append(self._assign(s, sec_mel, bass_s, counter_s if e >= 1 else None, st, pal, e))
            # sparse sections (intro/outro) in re-arrangement: thin out a large accompaniment
            accomp = [a for a in assigns if a.role not in ("melody", "bass", "rest")]
            if not st.is_preservation and e == 0 and len(accomp) >= 2:
                spec_of = {str(s.index): s for s in specs}
                quiet = max(accomp, key=lambda a: (not spec_of[a.part_id].locked_role, spec_of[a.part_id].center))
                if not spec_of[quiet.part_id].locked_role:
                    quiet.role, quiet.pattern, quiet.staff_roles = "rest", "original", None
            intent = (
                (["sparse", "medium", "full"][e] + f", {sec.function}")
                if not st.is_preservation
                else "preserve original"
            )
            sections.append(
                SectionPlan(
                    section_index=i,
                    label=sec.label,
                    intent=intent,
                    dynamics=dyn,
                    assignments=assigns,
                    counterline=counter_s is not None and e >= 1,
                    reharmonize=(not st.is_preservation) and f < 50 and occurrence >= 1,
                )
            )
        tonic_pc = (src.key_tonic + transpose) % 12
        tname = key_name(tonic_pc, src.key_mode).split(" ")[0]
        if not st.is_preservation:
            rationale.append(
                f"스타일 {st.style}, 원곡 유사도 {f}: "
                + (
                    "원곡 화성 리듬 유지"
                    if f >= 80
                    else ("스타일 텍스처로 재구성" if f >= 50 else "텍스처 재구성 + 반복 구간 재화성·멜로디 교대")
                )
            )
        return ArrangementPlan(
            variant=variant,
            global_=GlobalPlan(
                target_key=TargetKey(tonic=tname, mode=src.key_mode),
                transpose_semitones=transpose,
                style=st.style,
                texture_density=STYLE_DENSITY.get(st.style, 0.55),
                melody_backups=backups,
            ),
            sections=sections,
            rationale=rationale,
        )

    @staticmethod
    def _assign(
        s: MemberSpec,
        mel_s: MemberSpec,
        bass_s: MemberSpec | None,
        counter_s: MemberSpec | None,
        st: ArrangeSettings,
        pal: dict[str, tuple[Pattern, Pattern, Pattern]],
        e: int,
    ) -> Assignment:
        pid = str(s.index)
        pres = st.is_preservation
        f = st.fidelity
        harm_pat: Pattern
        if pres:
            harm_pat = "sustain" if st.mode == "preservation_skeleton" else "original"
        elif f >= 80:
            harm_pat = "original"
        else:
            harm_pat = pal["kb" if s.is_keyboard else ("gtr" if s.family == "plucked" and s.poly >= 3 else "harm")][e]
        bass_pat: Pattern = "original" if pres or f >= 80 else pal["bass"][e]
        if st.mode == "preservation_skeleton":
            bass_pat = "root_half"
        if s.index == mel_s.index:
            if s.is_keyboard:
                lh: PlanRole = "bass" if bass_s is not None and bass_s.index == s.index else "harmony_pad"
                # left-hand pattern: original (preservation / high fidelity) or the style's keyboard figure
                lh_pat: Pattern = "original"
                if not pres and f < 80:
                    kb = pal["kb"][e]
                    lh_pat = (
                        kb
                        if kb in ("arpeggio_up", "alberti", "broken_wide")
                        else (pal["bass"][e] if lh == "bass" else kb)
                    )
                return Assignment(part_id=pid, role="melody", pattern=lh_pat, staff_roles=["melody", lh])
            return Assignment(part_id=pid, role="melody", pattern="original")
        if bass_s is not None and s.index == bass_s.index:
            if s.is_keyboard:
                return Assignment(part_id=pid, role="bass", pattern=bass_pat, staff_roles=["harmony_pad", "bass"])
            return Assignment(part_id=pid, role="bass", pattern=bass_pat)
        if counter_s is not None and s.index == counter_s.index:
            pat: Pattern = "counterline" if e >= 2 else "guide_tones"
            return Assignment(part_id=pid, role="countermelody", pattern=pat)
        if s.locked_role in ("doubling",) or (
            not pres and e == 2 and st.style == "film" and s.monophonic and "doubling" in s.roles_suitable and f < 80
        ):
            return Assignment(part_id=pid, role="doubling", pattern="octave_double")
        role: PlanRole = (
            "harmony_rhythmic"
            if harm_pat in ("repeated_eighths", "repeated_quarters", "offbeat_comp", "strum_quarters", "strum_ballad")
            else ("arpeggio" if harm_pat in ("arpeggio_up", "alberti", "broken_wide") else "harmony_pad")
        )
        if s.is_keyboard:
            return Assignment(part_id=pid, role=role, pattern=harm_pat, staff_roles=[role, "harmony_pad"])
        return Assignment(part_id=pid, role=role, pattern=harm_pat)
