import pytest
from orchestrator_core.instruments import (
    InstrumentRegistry,
    MemberConfig,
    load_builtin_profiles,
    resolve_member,
)
from orchestrator_core.instruments.models import OverrideError
from orchestrator_core.pitch import midi_to_name, name_to_midi

MVP = {"violin", "viola", "cello", "flute", "piano"}
PHASE3 = {"double_bass", "electric_bass", "acoustic_guitar", "clarinet_bb", "alto_sax", "tenor_sax", "oboe",
          "trumpet_bb", "horn_f", "trombone", "voice_soprano", "voice_alto", "voice_tenor", "voice_bass"}  # fmt: skip


def test_builtin_profiles_load_and_cover_instruments():
    ids = {p.id for p in load_builtin_profiles()}
    assert ids == MVP | PHASE3


@pytest.mark.parametrize(
    ("iid", "lo", "hi"),
    [
        ("violin", "G3", "G7"),
        ("viola", "C3", "E6"),
        ("cello", "C2", "C6"),
        ("flute", "B3", "D7"),
        ("piano", "A0", "C8"),
    ],
)
def test_absolute_ranges_match_docs(iid, lo, hi):
    p = InstrumentRegistry().get(iid)
    assert p.range.absolute.min == name_to_midi(lo)
    assert p.range.absolute.max == name_to_midi(hi)


def test_flute_is_monophonic_and_mvp_instruments_non_transposing():
    reg = InstrumentRegistry()
    assert reg.get("flute").polyphony.max_simultaneous == 1
    for p in (reg.get(i) for i in MVP):
        assert p.transposition.chromatic == 0
        assert p.written_pitch(60) == 60


def test_resolve_defaults_and_narrowing_override():
    reg = InstrumentRegistry()
    r = resolve_member(reg.get("viola"), MemberConfig(instrument_id="viola", difficulty="beginner"))
    assert (r.comfortable.min, r.comfortable.max) == (48, 69)
    assert r.role == "inner_voice"
    assert "tremolo" not in r.techniques
    r2 = resolve_member(
        reg.get("cello"),
        MemberConfig(instrument_id="cello", overrides={"range": {"min": 36, "max": 60}}),
    )
    assert r2.range.max == 60 and r2.comfortable.max <= 60


def test_override_cannot_extend_range_or_exceed_polyphony():
    reg = InstrumentRegistry()
    with pytest.raises(OverrideError):
        bad = MemberConfig(instrument_id="violin", overrides={"range": {"min": 50, "max": 90}})
        resolve_member(reg.get("violin"), bad)
    with pytest.raises(OverrideError):
        resolve_member(reg.get("flute"), MemberConfig(instrument_id="flute", overrides={"max_simultaneous": 2}))
    with pytest.raises(OverrideError):
        resolve_member(reg.get("flute"), MemberConfig(instrument_id="flute", role="bass"))


def test_transposition_formula_for_future_bb_clarinet():
    base = InstrumentRegistry().get("violin").model_dump()
    base.update(id="clarinet_bb", transposition={"chromatic": -2, "diatonic": -1, "octave_display": 0})
    from orchestrator_core.instruments.models import InstrumentProfile

    clar = InstrumentProfile.model_validate(base)
    assert clar.written_pitch(name_to_midi("Bb3")) == name_to_midi("C4")


@pytest.mark.parametrize("midi", [21, 60, 61, 108, 0, 127])
def test_pitch_roundtrip(midi):
    assert name_to_midi(midi_to_name(midi)) == midi


@pytest.mark.parametrize(
    ("iid", "concert", "written"),
    [
        ("clarinet_bb", "Bb3", "C4"),  # sounds a major 2nd lower
        ("trumpet_bb", "Bb3", "C4"),
        ("alto_sax", "Eb3", "C4"),  # sounds a major 6th lower
        ("tenor_sax", "Bb2", "C4"),  # sounds a major 9th lower
        ("horn_f", "F3", "C4"),  # sounds a perfect 5th lower
        ("acoustic_guitar", "E2", "E3"),  # sounds an octave lower
        ("electric_bass", "E1", "E2"),
        ("double_bass", "E1", "E2"),
        ("voice_tenor", "C3", "C4"),  # treble clef 8vb
        ("oboe", "C4", "C4"),
        ("trombone", "C3", "C3"),
    ],
)
def test_transposing_instruments_written_pitch(iid, concert, written):
    assert InstrumentRegistry().get(iid).written_pitch(name_to_midi(concert)) == name_to_midi(written)


def test_profile_invariants():
    for p in load_builtin_profiles():
        if p.family in ("woodwind", "brass", "voice"):
            assert p.breath is not None and p.is_monophonic, p.id
        for lvl in ("beginner", "intermediate", "advanced", "professional"):
            # easier levels never demand faster rhythms or more notes at once than harder levels
            assert p.rhythm.min_note_beats["beginner"] >= p.rhythm.min_note_beats[lvl], p.id
            assert p.polyphony.by_level["beginner"] <= p.polyphony.by_level[lvl], p.id
            assert p.idiom.max_leap_semitones["beginner"] <= p.idiom.max_leap_semitones[lvl], p.id
        assert p.range.comfortable_by_level["beginner"].max <= p.range.comfortable_by_level["professional"].max
        assert p.written_range.max - p.written_range.min == p.range.absolute.max - p.range.absolute.min
        if p.fretted is not None:
            assert p.strings is not None and len(p.strings.open) >= 4
