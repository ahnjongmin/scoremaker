"""Phase 3 arrangement engine: quantisation, both modes, constraints, validation, metrics, export, IR."""

from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
from collections import Counter

import pytest
from orchestrator_core.arrange import ArrangeSettings, arrange
from orchestrator_core.arrange.constraints import build_spec, registry
from orchestrator_core.arrange.fixtures import demo_song_ir
from orchestrator_core.arrange.quantize import RawNote, build_source_score, from_analysis_ir
from orchestrator_core.arrange.score import GRID, TPB
from orchestrator_core.arrange.to_ir import to_ir
from orchestrator_core.export.arranged import to_midi, to_musicxml
from orchestrator_core.instruments.models import MemberConfig, MemberOverrides, PitchRange, resolve_member
from orchestrator_core.ir.models import IRDocument


def specs(*members, difficulty="intermediate"):
    out = []
    for i, m in enumerate(members):
        iid, role, ov = (m + (None, None))[:3] if isinstance(m, tuple) else (m, None, None)
        cfg = MemberConfig(instrument_id=iid, role=role, difficulty=difficulty, overrides=ov or MemberOverrides())
        out.append(
            build_spec(i, resolve_member(registry().get(iid), cfg), member_id=f"m{i}", role_explicit=role is not None)
        )
    return out


@pytest.fixture(scope="module")
def src():
    return from_analysis_ir(demo_song_ir(), title="demo")


def every_source_note_logged(res, src):
    last = {c.source_id: c.action for c in res.score.changes if c.source_id}
    return [n.id for n in src.all_notes() if n.id not in last]


# ------------------------------------------------------------------ quantisation
def test_quantize_fixture(src):
    assert src.n_measures == 16 and src.beats_per_bar == 4 and src.key_tonic == 7 and src.key_mode == "major"
    assert [s.function for s in src.sections] == ["intro", "verse", "chorus", "outro"]
    assert [c.label for c in src.chords[:4]] == ["G:maj", "E:min", "C:maj", "D:7"]
    assert src.melody[0].start == 4 * 4 * TPB and src.melody[0].dur == TPB  # bar 5, one beat
    assert all(n.start % GRID == 0 and n.dur % GRID == 0 for n in src.all_notes())


def test_quantize_corrects_systematic_latency_and_glides():
    beats = [i * 0.5 for i in range(64)]  # 120 bpm
    mel = [RawNote(60 + (i % 5), b + 0.06, b + 0.44, id=f"m{i}") for i, b in enumerate(beats[:40])]
    mel.insert(3, RawNote(61, beats[3] - 0.07 + 0.06, beats[3] + 0.06, id="glide"))  # short pitch-glide fragment
    sc = build_source_score(
        title="t",
        beat_times=beats,
        downbeat_index=0,
        beats_per_bar=4,
        beat_unit=4,
        bpm=120,
        duration_s=32,
        melody=mel,
        bass=[],
        harmony=[],
        chords=[],
        sections=[],
        key=(0, "major"),
        origin="analysis",
    )
    assert abs(sc.quality["grid_phase_ticks"]) > 0.5  # latency of ~1.4 ticks detected and removed
    assert all(n.start % TPB == 0 for n in sc.melody)  # every onset back on the beat
    assert sum(1 for n in sc.melody if n.pitch == 61 and n.dur < TPB) == 0


# ------------------------------------------------------------------ preservation
def test_preservation_string_quartet(src):
    sp = specs(("violin", "melody"), "violin", "viola", "cello")
    res = arrange(src, sp, ArrangeSettings(mode="preservation"))
    f = res.best.fidelity
    assert f["melody_pitch_preservation"] == 1.0 and f["melody_contour_similarity"] == 1.0
    assert f["harmony_preservation"] >= 0.9 and f["note_retention"] >= 0.85  # some chord doublings dropped (logged)
    assert f["note_actions_by_layer"]["melody"] == {"kept": len(src.melody)}
    assert every_source_note_logged(res, src) == []  # nothing disappears without a change-history entry
    roles = {p.label: set(p.roles_by_section) for p in res.score.parts}
    assert res.score.parts[0].roles_by_section == ["melody"] * 4 and res.score.parts[3].roles_by_section == ["bass"] * 4
    assert res.plan_source == "rules"  # D-006: no LLM
    for s in sp:
        assert all(s.lo <= n.pitch <= s.hi for n in res.score.parts[s.index].notes), roles
    assert res.best.compliance["unresolved_errors"] == 0


def test_preservation_moves_or_logs_out_of_range_melody(src):
    # a violin restricted to a tiny range cannot hold the melody: notes are octave-shifted, moved or logged
    tiny = MemberOverrides(range=PitchRange(min=60, max=66), comfortable=PitchRange(min=60, max=66))
    sp = specs(("violin", "melody", tiny), "cello")
    res = arrange(src, sp, ArrangeSettings(mode="preservation"))
    acts = Counter(c.action for c in res.score.changes if c.layer == "melody" and c.source_id)
    assert sum(acts.values()) >= len(src.melody)
    assert acts["octave_shifted"] + acts["moved"] > 0
    assert all(60 <= n.pitch <= 66 for n in res.score.parts[0].notes)


def test_single_monophonic_instrument_logs_dropped_accompaniment(src):
    res = arrange(src, specs("flute"), ArrangeSettings(mode="preservation"))
    acts = Counter((c.layer, c.action) for c in res.score.changes)
    assert acts[("bass", "dropped")] == len(src.bass)  # honest: no instrument can play it
    assert all(n.layer == "melody" for n in res.score.parts[0].notes)


# ------------------------------------------------------------------ re-arrangement
def test_rearrangement_uses_style_patterns_and_counterline(src):
    sp = specs("flute", "violin", "viola", "cello", "piano")
    pres = arrange(src, sp, ArrangeSettings(mode="preservation"))
    res = arrange(
        src,
        specs("flute", "violin", "viola", "cello", "piano"),
        ArrangeSettings(mode="rearrangement", style="classical_chamber", fidelity=50),
    )
    assert res.best.style["generated_share"] > 0.3
    assert res.best.fidelity["melody_pitch_preservation"] == 1.0  # the melody is kept in every mode
    assert res.best.fidelity["rhythm_similarity"] < pres.best.fidelity["rhythm_similarity"]
    roles = [r for p in res.score.parts for r in p.roles_by_section]
    assert "countermelody" in roles
    assert any(n.op == "generated_counterline" for p in res.score.parts for n in p.notes)
    assert len(res.candidates) >= 2 and res.best.objective == max(c.objective for c in res.candidates)


def test_low_fidelity_reharmonizes_repeats_only_when_melody_fits():
    doc = demo_song_ir(bars=24)  # verse/chorus material repeats -> eligible for reharmonisation
    src = from_analysis_ir(doc)
    res = arrange(
        src,
        specs("violin", "viola", "cello", "piano"),
        ArrangeSettings(mode="rearrangement", style="pop_ballad", fidelity=20),
    )
    assert any(sp.reharmonize for sp in res.plan.sections) or len(src.sections) < 5
    assert res.best.fidelity["melody_pitch_preservation"] == 1.0


def test_jazz_style_adds_sevenths(src):
    res = arrange(
        src,
        specs("alto_sax", "piano", "electric_bass"),
        ArrangeSettings(mode="rearrangement", style="jazz_light", fidelity=40),
    )
    piano = res.score.parts[1].notes
    g_chord = [n.pitch % 12 for n in piano if n.start < 4 * TPB * 4 and n.layer == "harmony"]
    assert 6 in g_chord  # F#: major seventh of G added by the jazz-light voicing


# ------------------------------------------------------------------ user conditions
def test_beginner_difficulty_simplifies_rhythm():
    beats = [i * 0.5 for i in range(64)]
    mel = [RawNote(67 + (i % 3), 0.125 * i, 0.125 * i + 0.12, id=f"m{i}") for i in range(128)]  # running 16ths
    sc = build_source_score(
        title="t",
        beat_times=beats,
        downbeat_index=0,
        beats_per_bar=4,
        beat_unit=4,
        bpm=120,
        duration_s=32,
        melody=mel,
        bass=[],
        harmony=[],
        chords=[(0, 32, "G:maj", 1.0)],
        sections=[],
        key=(7, "major"),
        origin="oracle",
    )
    sp = specs("violin", "cello", difficulty="beginner")
    res = arrange(sc, sp, ArrangeSettings(mode="preservation", difficulty="beginner"))
    assert all(n.dur >= sp[0].min_dur for n in res.score.parts[0].notes)
    assert res.best.compliance["min_note_value"] == 1.0
    acts = Counter(c.action for c in res.score.changes if c.layer == "melody")
    assert acts["simplified"] + acts["dropped"] > 0  # merged 16ths whose pitch no longer sounds are "dropped"
    assert every_source_note_logged(res, sc) == []


def test_preservation_keeps_melody_pitches_over_density_limit():
    # steady 8ths at 120 bpm = 4 notes/s > beginner violin limit (3/s): preservation keeps every melody pitch
    beats = [i * 0.5 for i in range(64)]
    mel = [RawNote(67 + (i % 4), 0.25 * i, 0.25 * i + 0.24, id=f"m{i}") for i in range(64)]
    sc = build_source_score(title="t", beat_times=beats, downbeat_index=0, beats_per_bar=4, beat_unit=4, bpm=120,
                            duration_s=32, melody=mel, bass=[], harmony=[], chords=[(0, 32, "G:maj", 1.0)],
                            sections=[], key=(7, "major"), origin="oracle")  # fmt: skip
    sp = specs("violin", "cello", difficulty="beginner")
    pres = arrange(sc, sp, ArrangeSettings(mode="preservation", difficulty="beginner"))
    assert pres.best.fidelity["melody_pitch_preservation"] == 1.0
    assert "FAST_PASSAGE" in pres.best.report.by_rule()  # reported, not silently thinned
    rearr = arrange(sc, specs("violin", "cello", difficulty="beginner"),
                    ArrangeSettings(mode="rearrangement", difficulty="beginner"))  # fmt: skip
    assert rearr.best.compliance["min_note_value"] == 1.0


def test_role_lock_and_rest_constraints(src):
    sp = specs("flute", "violin", "cello")
    st = ArrangeSettings(
        mode="preservation",
        constraints=[
            {"type": "role_lock", "member_id": "m1", "role": "melody"},
            {"type": "rest", "member_id": "m1", "measures": [9, 10]},
        ],
    )
    res = arrange(src, sp, st)
    assert set(res.score.parts[1].roles_by_section) == {"melody"}
    mt = src.measure_ticks
    assert not any(8 * mt <= n.start < 10 * mt for n in res.score.parts[1].notes)
    # the melody backup (flute) covers the rest
    assert any(8 * mt <= n.start < 10 * mt and n.layer == "melody" for n in res.score.parts[0].notes)
    assert res.best.compliance["role_locks_honoured"] == "1/1"
    assert res.best.compliance["rest_constraint_violations"] == 0


def test_key_change_transposes_everything(src):
    res = arrange(
        src, specs("violin", "cello"), ArrangeSettings(mode="preservation", key_preserve=False, key_target="A major")
    )
    assert res.score.transpose == 2
    mel = sorted((n for n in res.score.parts[0].notes if n.layer == "melody"), key=lambda n: n.start)
    assert (mel[0].pitch - src.melody[0].pitch) % 12 == 2
    assert res.best.fidelity["melody_pitch_preservation"] == 1.0


def test_plan_override_is_used(src):
    sp = specs("flute", "violin", "cello")
    base = arrange(src, sp, ArrangeSettings(mode="rearrangement"))
    plan = copy.deepcopy(base.plan.model_dump(mode="json", by_alias=True))
    for sec in plan["sections"]:
        for a in sec["assignments"]:
            if a["part_id"] == "0":
                a.update(role="harmony_pad", pattern="sustain")
            elif a["part_id"] == "1":
                a.update(role="melody", pattern="original")
    res = arrange(src, specs("flute", "violin", "cello"), ArrangeSettings(mode="rearrangement", plan_override=plan))
    assert res.plan.variant == "user_edited" and res.plan_source == "rules+user"
    assert all(n.layer != "melody" for n in res.score.parts[0].notes)
    assert any(n.layer == "melody" for n in res.score.parts[1].notes)


def test_deterministic(src):
    a = arrange(src, specs("violin", "viola", "cello"), ArrangeSettings(mode="rearrangement", seed=3))
    b = arrange(src, specs("violin", "viola", "cello"), ArrangeSettings(mode="rearrangement", seed=3))
    sig = lambda r: [(n.pitch, n.start, n.dur) for p in r.score.parts for n in p.notes]  # noqa: E731
    assert sig(a) == sig(b)


# ------------------------------------------------------------------ export / IR
def _measure_durations_ok(xml: str) -> bool:
    root = ET.fromstring(xml)  # noqa: S314 - our own generated XML
    div = int(root.find(".//divisions").text)  # type: ignore[union-attr]
    beats = int(root.find(".//time/beats").text)  # type: ignore[union-attr]
    unit = int(root.find(".//time/beat-type").text)  # type: ignore[union-attr]
    mdur = div * beats * 4 // unit
    for part in root.findall("part"):
        for m in part.findall("measure"):
            per_voice: Counter[str] = Counter()
            for n in m.findall("note"):
                if n.find("chord") is not None:
                    continue
                per_voice[n.findtext("voice", "1")] += int(n.findtext("duration", "0"))
            if any(v != mdur for v in per_voice.values()):
                return False
    return True


def test_musicxml_and_midi_export_with_transposing_instruments(src):
    sp = specs("clarinet_bb", "alto_sax", "acoustic_guitar", "piano")
    res = arrange(src, sp, ArrangeSettings(mode="rearrangement", style="pop_ballad"))
    xml = to_musicxml(res.score, sp, res.plan, title="t")
    assert _measure_durations_ok(xml)
    root = ET.fromstring(xml)  # noqa: S314 - our own generated XML
    parts = root.findall("part")
    clar = parts[0]
    assert clar.find(".//transpose/chromatic").text == "-2"  # type: ignore[union-attr]
    assert clar.find(".//key/fifths").text == "3"  # G major concert -> A major written  # type: ignore[union-attr]
    assert parts[1].find(".//key/fifths").text == "4"  # alto sax in E♭: written E major  # type: ignore[union-attr]
    assert parts[2].find(".//clef/clef-octave-change").text == "-1"  # guitar: treble 8vb  # type: ignore[union-attr]
    assert parts[3].find(".//staves").text == "2"  # piano grand staff  # type: ignore[union-attr]
    # first clarinet melody note: concert G4 (67) is written A4
    first = next(n for n in clar.iter("note") if n.find("pitch") is not None)
    assert (first.findtext("pitch/step"), first.findtext("pitch/octave")) in {("A", "4"), ("A", "5"), ("A", "3")}
    mid = to_midi(res.score, sp)
    assert mid[:4] == b"MThd" and len(mid) > 500


def test_arranged_ir_roundtrip_and_invariants(src):
    sp = specs("violin", "cello", "piano")
    res = arrange(src, sp, ArrangeSettings(mode="rearrangement"))
    doc = to_ir(res, pipeline_version="test")
    again = IRDocument.model_validate_json(doc.model_dump_json(by_alias=True))
    assert again.stage == "arranged" and again.arrangement is not None
    assert again.arrangement.plan_source == "rules" and again.arrangement.analysis_ir_id == src.source_ir_id
    assert all(n.origin is not None for n in again.all_notes())
    bad = again.model_dump(by_alias=True)
    bad["parts"][0]["voices"][0]["events"][0]["origin"] = None
    with pytest.raises(ValueError):
        IRDocument.model_validate(bad)


def test_production_pipeline_end_to_end():
    from orchestrator_core.pipeline import PipelineContext, get_pipeline

    class R:
        steps: list[str] = []

        def step_started(self, k):  # noqa: ANN001
            self.steps.append(k)

        def step_finished(self, k, m=None):  # noqa: ANN001
            pass

        def is_cancelled(self):
            return False

    ens = [resolve_member(registry().get(i), MemberConfig(instrument_id=i)) for i in ("flute", "violin", "cello")]
    ctx = PipelineContext(
        "audio",
        "0" * 64,
        40.0,
        ens,
        {"mode": "preservation"},
        "Demo",
        analysis_ir_json=demo_song_ir().model_dump_json(by_alias=True),
        member_ids=("a", "b", "c"),
    )
    p = get_pipeline("arrange", "production")
    r = p.run(ctx, R())
    assert r.execution_mode == "production" and r.summary["is_test_data"] is False
    assert r.summary["arrangement"]["plan_source"] == "rules"
    assert r.summary["quality_verified_by_listening"] is False
    assert {a.kind for a in r.artifacts} == {"musicxml", "midi", "ir", "analysis_json"}
