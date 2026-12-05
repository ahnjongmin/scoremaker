"""ArrangedScore -> Musical IR (stage="arranged")."""

from __future__ import annotations

from fractions import Fraction
from typing import Any

from orchestrator_core.ir import models as ir

from . import ENGINE_NAME, ENGINE_VERSION, ArrangementResult
from .score import TPB
from .theory import key_fifths, key_name


def _rat(ticks: int) -> tuple[int, int]:
    f = Fraction(ticks, TPB)
    return f.numerator, f.denominator


def to_ir(res: ArrangementResult, *, pipeline_version: str, input_sha256: str = "",
          settings_snapshot: dict[str, Any] | None = None, seed: int = 0) -> ir.IRDocument:  # fmt: skip
    sc = res.score
    src = sc.source
    bpm = sc.tempo_bpm or src.bpm
    spt = 60.0 / bpm / TPB
    arranger = ir.Source(kind="arranger", adapter=ENGINE_NAME, adapter_version=ENGINE_VERSION)
    parts: list[ir.Part] = []
    for p in sc.parts:
        s = res.specs[p.member_index]
        voices: dict[int, list[ir.Note]] = {}
        for n in sorted(p.notes, key=lambda n: (n.start, n.pitch)):
            vno = n.staff
            voices.setdefault(vno, []).append(ir.Note(
                id=n.id, pitch=ir.Pitch(midi=n.pitch), start_s=round(n.start * spt, 4),
                duration_s=round(max(n.dur, 1) * spt, 4), pos=_rat(n.start), duration=_rat(n.dur), velocity=n.vel,
                voice=vno, role=n.layer or None, confidence=1.0, source=arranger, staff=n.staff,
                origin=ir.NoteOrigin(source_note_ids=list(n.src), operation=n.op, octave_shift=n.octave_shift,
                                     generator=n.generator, layer=n.layer or None),
            ))  # fmt: skip
        parts.append(ir.Part(
            name=p.label, instrument_id=p.instrument_id, member_id=p.member_id, roles_by_section=p.roles_by_section,
            voices=[ir.Voice(number=k, role=None, events=v) for k, v in sorted(voices.items())] or
            [ir.Voice(number=1, events=[])], midi_program=s.midi_program,
        ))  # fmt: skip
    tonic = (src.key_tonic + sc.transpose) % 12
    mt = src.measure_ticks
    measures = [ir.Measure(index=m, number=str(m + 1), start_pos=_rat(m * mt), length=_rat(mt),
                           start_s=round(m * mt * spt, 4), end_s=round((m + 1) * mt * spt, 4))
                for m in range(src.n_measures)]  # fmt: skip
    gsrc = ir.Source(kind="arranger", adapter=ENGINE_NAME, adapter_version=ENGINE_VERSION)
    name = key_name(tonic, src.key_mode).split(" ")[0]
    glob = ir.GlobalInfo(
        duration_s=round(src.total_ticks * spt, 4),
        tempo_map=[ir.TempoEvent(time_s=0.0, pos=(0, 1), bpm=round(bpm, 3), confidence=1.0, source=gsrc)],
        beat_grid=[ir.Beat(time_s=round(b * TPB * spt, 4), is_downbeat=b % src.beats_per_bar == 0,
                           beat_in_bar=b % src.beats_per_bar + 1, confidence=1.0)
                   for b in range(src.n_measures * src.beats_per_bar)],
        time_signatures=[ir.TimeSignatureEvent(measure_index=0, time_s=0.0, numerator=src.beats_per_bar,
                                               denominator=src.beat_unit, confidence=1.0, source=gsrc)],
        key_map=[ir.KeyEvent(time_s=0.0, pos=(0, 1), tonic=name, mode=src.key_mode,
                             fifths=key_fifths(tonic, src.key_mode), confidence=1.0, source=gsrc)],
        measures=measures,
        sections=[ir.Section(label=s.label, function=s.function if s.function in (
            "intro", "verse", "prechorus", "chorus", "bridge", "interlude", "outro") else "other",
            start_measure=s.start_measure, end_measure=s.end_measure, start_s=round(s.start_measure * mt * spt, 4),
            end_s=round((s.end_measure + 1) * mt * spt, 4), confidence=1.0, source=gsrc) for s in src.sections],
        chords=[ir.ChordEvent(time_s=round(c.start * spt, 4), end_s=round(c.end * spt, 4), pos=_rat(c.start),
                              duration=_rat(c.end - c.start), root=None if c.root is None else
                              key_name((c.root + sc.transpose) % 12, "major").split(" ")[0], quality=c.quality,
                              label=c.label, confidence=round(c.conf, 4), source=gsrc) for c in src.chords],
    )  # fmt: skip
    summ = res.summary()
    return ir.IRDocument(
        stage="arranged",
        provenance=ir.Provenance(pipeline_version=pipeline_version, input_sha256=input_sha256, input_kind="audio",
                                 execution_mode="production", seed=seed,
                                 adapters=[ir.AdapterRun(name=ENGINE_NAME, version=ENGINE_VERSION,
                                                         execution_mode="production", step="arrange")]),  # fmt: skip
        global_=glob, parts=parts,
        arrangement=ir.ArrangementMetadata(
            analysis_ir_id=src.source_ir_id, mode=res.settings.mode, engine_version=f"{ENGINE_NAME} {ENGINE_VERSION}",
            settings=settings_snapshot or {}, ensemble=[s.snapshot() for s in res.specs],
            plan=res.plan.model_dump(mode="json", by_alias=True), plan_source=res.plan_source,
            transposition_semitones=sc.transpose, tempo_scale=round(bpm / src.bpm, 4) if src.bpm else 1.0,
            fidelity_metrics={k: v for k, v in summ["fidelity"].items()}, seed=seed, source_kind=src.origin,
        ),
        diagnostics={"objective": summ["objective"], "objective_terms": summ["objective_terms"],
                     "validation_counts": summ["validation"]["counts"]},
    )  # fmt: skip
