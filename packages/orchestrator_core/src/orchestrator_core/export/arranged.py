"""Arranged score -> MusicXML 4.0 (partwise) and Standard MIDI File.

MusicXML: divisions from the tick grid, measures filled with rests per voice, ties across barlines and inside
measures, multiple voices per staff (backup), piano grand staff, transposing instruments written at written pitch
with <transpose>, key spelled from the (written) key signature, clefs incl. treble-8vb, tempo, rehearsal marks at
section starts and section dynamics.
"""

from __future__ import annotations

import io
from collections import defaultdict
from xml.sax.saxutils import escape

import mido

from orchestrator_core.arrange.constraints import MemberSpec
from orchestrator_core.arrange.plan import ArrangementPlan
from orchestrator_core.arrange.score import TPB, ANote, ArrangedScore
from orchestrator_core.arrange.theory import key_fifths, spell

_CLEF = {"treble": ("G", 2), "bass": ("F", 4), "alto": ("C", 3), "tenor": ("C", 4)}
# (ticks in quarter units -> type, dots)
_TYPES = [
    (4.0, "whole", 0),
    (3.0, "half", 1),
    (2.0, "half", 0),
    (1.5, "quarter", 1),
    (1.0, "quarter", 0),
    (0.75, "eighth", 1),
    (0.5, "eighth", 0),
    (0.375, "16th", 1),
    (0.25, "16th", 0),
    (0.125, "32nd", 0),
]


def _fifths_shift(semitones_up: int) -> int:
    f = (7 * semitones_up) % 12
    return f - 12 if f > 6 else f


def _norm_fifths(f: int) -> int:
    while f > 7:
        f -= 12
    while f < -7:
        f += 12
    return f


class _Writer:
    def __init__(
        self, score: ArrangedScore, specs: list[MemberSpec], plan: ArrangementPlan | None, title: str, subtitle: str
    ) -> None:
        self.s, self.specs, self.plan = score, specs, plan
        self.title, self.subtitle = title, subtitle
        src = score.source
        self.bpb, self.unit = src.beats_per_bar, src.beat_unit
        self.mt = src.measure_ticks
        self.div = TPB * self.unit // 4  # divisions per quarter
        self.q = self.div  # ticks per quarter (1 tick = 1 division since TPB ticks = one beat unit)
        self.n_meas = src.n_measures
        self.concert_fifths = key_fifths((src.key_tonic + score.transpose) % 12, src.key_mode)
        self.mode = src.key_mode

    # -------------------------------------------------------------- durations
    def _pieces(self, pos: int, dur: int) -> list[int]:
        """Split a duration starting at measure position ``pos`` into notatable values (beat-aware)."""
        out = []
        beat = TPB
        while dur > 0:
            for qv, _, dots in _TYPES:
                v = int(round(qv * self.q))
                if v <= 0 or v > dur:
                    continue
                if v >= beat:
                    if pos % beat != 0:
                        continue
                    if self.bpb == 4 and v == 3 * beat and pos % (2 * beat) != 0:
                        continue
                    if self.bpb == 4 and v == 2 * beat and pos % (2 * beat) != 0:
                        continue
                else:
                    unit = v * 2 // 3 if dots else v
                    if unit == 0 or pos % unit != 0 or (pos % beat) + v > beat:
                        continue
                out.append(v)
                pos += v
                dur -= v
                break
            else:
                v = min(dur, max(1, self.q // 8))
                out.append(v)
                pos += v
                dur -= v
        return out

    def _type(self, v: int) -> tuple[str, int]:
        qv = v / self.q
        for t, name, dots in _TYPES:
            if abs(t - qv) < 1e-6:
                return name, dots
        return "16th", 0

    # -------------------------------------------------------------- voices
    @staticmethod
    def _voices(notes: list[ANote]) -> list[list[tuple[int, int, list[ANote]]]]:
        groups: dict[tuple[int, int], list[ANote]] = defaultdict(list)
        for n in notes:
            groups[(n.start, n.dur)].append(n)
        order = sorted(
            groups,
            key=lambda k: (
                k[0],
                0 if any(n.layer == "melody" for n in groups[k]) else 1,
                -max(n.pitch for n in groups[k]),
                -k[1],
            ),
        )
        voices: list[list[tuple[int, int, list[ANote]]]] = []
        cursors: list[int] = []
        for k in order:
            for vi, cur in enumerate(cursors):
                if cur <= k[0]:
                    voices[vi].append((k[0], k[1], groups[k]))
                    cursors[vi] = k[0] + k[1]
                    break
            else:
                voices.append([(k[0], k[1], groups[k])])
                cursors.append(k[0] + k[1])
        return voices  # never truncate: every event is written (rare >4-voice staves get extra voices)

    # -------------------------------------------------------------- xml
    def part_xml(self, pid: str, s: MemberSpec, notes: list[ANote]) -> str:
        tr = s.transposition
        chrom = int(tr.get("chromatic", 0))
        octd = int(tr.get("octave_display", 0))
        written_shift = -chrom - 12 * octd
        w_fifths = (
            _norm_fifths(self.concert_fifths + _fifths_shift(written_shift % 12))
            if written_shift % 12
            else self.concert_fifths
        )
        staves = 2 if s.is_keyboard else 1
        by_staff: dict[int, list[ANote]] = defaultdict(list)
        for n in notes:
            by_staff[min(staves, max(1, n.staff))].append(n)
        staff_voices = {st: self._voices(by_staff.get(st, [])) or [[]] for st in range(1, staves + 1)}
        # direction marks per measure
        rehearsal: dict[int, str] = {}
        dyn: dict[int, str] = {}
        for i, sec in enumerate(self.s.source.sections):
            rehearsal[sec.start_measure] = sec.label
            if self.plan and i < len(self.plan.sections):
                dyn[sec.start_measure] = self.plan.sections[i].dynamics
        out = [f'<part id="{pid}">']
        for m in range(self.n_meas):
            ms, me = m * self.mt, (m + 1) * self.mt
            out.append(f'<measure number="{m + 1}">')
            if m == 0:
                out.append(self._attributes(s, w_fifths, staves, chrom, octd))
                bpm = self.s.tempo_bpm or self.s.source.bpm
                unit = "quarter" if self.unit == 4 else "eighth"
                out.append(
                    f'<direction placement="above"><direction-type><metronome><beat-unit>{unit}</beat-unit>'
                    f"<per-minute>{round(bpm)}</per-minute></metronome></direction-type>"
                    f'<sound tempo="{round(bpm, 2)}"/></direction>'
                )
            if m in rehearsal and pid == "P1":
                out.append(
                    f'<direction placement="above"><direction-type><rehearsal>{escape(rehearsal[m])}</rehearsal>'
                    f"</direction-type></direction>"
                )
            if m in dyn and notes:
                out.append(
                    f'<direction placement="below"><direction-type><dynamics><{dyn[m]}/></dynamics>'
                    f"</direction-type><staff>1</staff></direction>"
                )
            first = True
            for st in range(1, staves + 1):
                for vi, voice in enumerate(staff_voices[st]):
                    if not first:
                        out.append(f"<backup><duration>{self.mt}</duration></backup>")
                    first = False
                    vno = vi + 1 + (st - 1) * 10
                    out.append(
                        self._voice_measure(voice, ms, me, vno, st if staves > 1 else None, written_shift, w_fifths)
                    )
            if m == self.n_meas - 1:
                out.append('<barline location="right"><bar-style>light-heavy</bar-style></barline>')
            out.append("</measure>")
        out.append("</part>")
        return "".join(out)

    def _attributes(self, s: MemberSpec, fifths: int, staves: int, chrom: int, octd: int) -> str:
        a = [
            f"<attributes><divisions>{self.div}</divisions>",
            f"<key><fifths>{fifths}</fifths><mode>{self.mode}</mode></key>",
            f"<time><beats>{self.bpb}</beats><beat-type>{self.unit}</beat-type></time>",
        ]
        if staves > 1:
            a.append(f"<staves>{staves}</staves>")
            a.append('<clef number="1"><sign>G</sign><line>2</line></clef>')
            a.append('<clef number="2"><sign>F</sign><line>4</line></clef>')
        else:
            sign, line = _CLEF.get(s.clef, ("G", 2))
            oc = "<clef-octave-change>-1</clef-octave-change>" if (chrom == -12 and s.clef == "treble") else ""
            a.append(f"<clef><sign>{sign}</sign><line>{line}</line>{oc}</clef>")
        if chrom or octd:
            octave = int(chrom / 12)
            rem = chrom - 12 * octave
            diat = int(s.transposition.get("diatonic", 0)) - 7 * octave
            a.append(
                f"<transpose><diatonic>{diat}</diatonic><chromatic>{rem}</chromatic>"
                + (f"<octave-change>{octave + octd}</octave-change>" if octave or octd else "")
                + "</transpose>"
            )
        a.append("</attributes>")
        return "".join(a)

    def _voice_measure(
        self,
        voice: list[tuple[int, int, list[ANote]]],
        ms: int,
        me: int,
        vno: int,
        staff: int | None,
        wshift: int,
        fifths: int,
    ) -> str:
        out: list[str] = []
        pos = ms
        evs = [e for e in voice if e[0] < me and e[0] + e[1] > ms]
        for start, dur, grp in evs:
            s0, e0 = max(start, ms), min(start + dur, me)
            if s0 > pos:
                out += self._rest(pos - ms, s0 - pos, vno, staff)
                pos = s0
            tie_in = start < ms
            tie_out = start + dur > me
            pieces = self._pieces(s0 - ms, e0 - s0)
            for i, v in enumerate(pieces):
                ti = tie_in or i > 0
                to = tie_out or i < len(pieces) - 1
                for j, n in enumerate(sorted(grp, key=lambda n: n.pitch)):
                    out.append(
                        self._note(n.pitch + wshift, v, vno, staff, chord=j > 0, tie_in=ti, tie_out=to, fifths=fifths)
                    )
            pos = e0
        if pos < me:
            out += self._rest(pos - ms, me - pos, vno, staff, whole=pos == ms and vno in (1, 11))
        return "".join(out)

    def _rest(self, mpos: int, dur: int, vno: int, staff: int | None, whole: bool = False) -> list[str]:
        st = f"<staff>{staff}</staff>" if staff else ""
        if whole and dur == self.mt:
            return [f'<note><rest measure="yes"/><duration>{dur}</duration><voice>{vno}</voice>{st}</note>']
        out = []
        for v in self._pieces(mpos, dur):
            t, dots = self._type(v)
            out.append(
                f"<note><rest/><duration>{v}</duration><voice>{vno}</voice><type>{t}</type>"
                + "<dot/>" * dots
                + f"{st}</note>"
            )
        return out

    def _note(
        self, midi: int, v: int, vno: int, staff: int | None, chord: bool, tie_in: bool, tie_out: bool, fifths: int
    ) -> str:
        step, alter, octave = spell(midi, fifths)
        t, dots = self._type(v)
        st = f"<staff>{staff}</staff>" if staff else ""
        ties = ('<tie type="stop"/>' if tie_in else "") + ('<tie type="start"/>' if tie_out else "")
        tied = ('<tied type="stop"/>' if tie_in else "") + ('<tied type="start"/>' if tie_out else "")
        return (
            "<note>"
            + ("<chord/>" if chord else "")
            + f"<pitch><step>{step}</step>"
            + (f"<alter>{alter}</alter>" if alter else "")
            + f"<octave>{octave}</octave></pitch><duration>{v}</duration>{ties}<voice>{vno}</voice>"
            + f"<type>{t}</type>"
            + "<dot/>" * dots
            + st
            + (f"<notations>{tied}</notations>" if tied else "")
            + "</note>"
        )

    def document(self) -> str:
        parts = self.s.parts
        head = [
            '<?xml version="1.0" encoding="UTF-8" standalone="no"?>',
            '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" '
            '"http://www.musicxml.org/dtds/partwise.dtd">',
            '<score-partwise version="4.0">',
            f"<work><work-title>{escape(self.title)}</work-title></work>",
            f'<identification><creator type="arranger">{escape(self.subtitle)}</creator>'
            "<encoding><software>AI Orchestrator arrange-engine</software></encoding></identification>",
            "<part-list>",
        ]
        for i, p in enumerate(parts):
            s = self.specs[p.member_index]
            head.append(
                f'<score-part id="P{i + 1}"><part-name>{escape(p.label)}</part-name>'
                f'<score-instrument id="P{i + 1}-I1"><instrument-name>{escape(p.label)}</instrument-name>'
                f'</score-instrument><midi-instrument id="P{i + 1}-I1"><midi-channel>{_channel(i) + 1}'
                f"</midi-channel><midi-program>{s.midi_program}</midi-program></midi-instrument>"
                "</score-part>"
            )
        head.append("</part-list>")
        body = [self.part_xml(f"P{i + 1}", self.specs[p.member_index], p.notes) for i, p in enumerate(parts)]
        return "".join(head) + "".join(body) + "</score-partwise>"


def _channel(i: int) -> int:
    ch = i % 15
    return ch + 1 if ch >= 9 else ch


def to_musicxml(
    score: ArrangedScore,
    specs: list[MemberSpec],
    plan: ArrangementPlan | None = None,
    title: str = "Arrangement",
    subtitle: str = "",
) -> str:
    return _Writer(score, specs, plan, title, subtitle).document()


def to_midi(score: ArrangedScore, specs: list[MemberSpec], title: str = "Arrangement") -> bytes:
    src = score.source
    ppq = 480
    factor = ppq * 4 // src.beat_unit // TPB  # MIDI ticks per engine tick
    mf = mido.MidiFile(type=1, ticks_per_beat=ppq, charset="utf-8")
    meta = mido.MidiTrack()
    meta.append(mido.MetaMessage("track_name", name=title[:120], time=0))
    bpm = score.tempo_bpm or src.bpm
    qbpm = bpm * 4 / src.beat_unit if src.beat_unit != 4 else bpm
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(qbpm), time=0))
    meta.append(mido.MetaMessage("time_signature", numerator=src.beats_per_bar, denominator=src.beat_unit, time=0))
    mf.tracks.append(meta)
    for i, p in enumerate(score.parts):
        s = specs[p.member_index]
        ch = _channel(i)
        tr = mido.MidiTrack()
        tr.append(mido.MetaMessage("track_name", name=p.label[:120], time=0))
        tr.append(mido.Message("program_change", program=s.midi_program - 1, channel=ch, time=0))
        ev: list[tuple[int, int, str, int, int]] = []
        for n in p.notes:
            ev.append((n.start * factor, 1, "note_on", n.pitch, n.vel))
            ev.append((n.end * factor, 0, "note_off", n.pitch, 0))
        ev.sort()
        last = 0
        for t, _, typ, pitch, vel in ev:
            tr.append(mido.Message(typ, note=pitch, velocity=vel, channel=ch, time=t - last))
            last = t
        mf.tracks.append(tr)
    buf = io.BytesIO()
    mf.save(file=buf)
    return buf.getvalue()
