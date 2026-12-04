import pytest
from orchestrator_core.instruments import (
    InstrumentRegistry,
    MemberConfig,
    load_builtin_profiles,
    resolve_member,
)
from orchestrator_core.instruments.models import OverrideError
from orchestrator_core.pitch import midi_to_name, name_to_midi


def test_builtin_profiles_load_and_cover_mvp_instruments():
    ids = {p.id for p in load_builtin_profiles()}
    assert ids == {"violin", "viola", "cello", "flute", "piano"}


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
    for p in reg.all():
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
