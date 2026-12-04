import io
import xml.etree.ElementTree as ET  # noqa: S405 - parsing our own output

import mido
import pytest
from orchestrator_core.instruments import InstrumentRegistry, MemberConfig, resolve_member
from orchestrator_core.pipeline import MockNotAllowedError, PipelineCancelled, PipelineContext, get_pipeline


class Recorder:
    def __init__(self, cancel_after=None):
        self.events = []
        self.cancel_after = cancel_after

    def step_started(self, key):
        self.events.append(("start", key))

    def step_finished(self, key, metrics=None):
        assert metrics["execution_mode"] == "mock"
        self.events.append(("done", key))

    def is_cancelled(self):
        return self.cancel_after is not None and len(self.events) >= self.cancel_after


def _ensemble():
    reg = InstrumentRegistry()
    cfg = [
        MemberConfig(instrument_id="violin", label="Violin I", role="melody"),
        MemberConfig(instrument_id="violin", label="Violin II", role="harmony_rhythmic"),
        MemberConfig(instrument_id="viola", difficulty="beginner"),
        MemberConfig(instrument_id="cello"),
        MemberConfig(instrument_id="flute", role="countermelody"),
        MemberConfig(instrument_id="piano"),
    ]
    return [resolve_member(reg.get(c.instrument_id), c) for c in cfg]


def _ctx():
    return PipelineContext("audio", "0" * 64, 180.0, _ensemble(), {"mode": "rearrangement"}, "Test Song")


def test_mock_refused_in_production():
    with pytest.raises(MockNotAllowedError):
        get_pipeline("mock", "production")


def test_mock_pipeline_runs_all_steps_and_labels_everything():
    pipe = get_pipeline("mock", "development")
    rec = Recorder()
    res = pipe.run(_ctx(), rec)
    assert res.execution_mode == "mock"
    assert res.summary["is_test_data"] is True
    assert [k for t, k in rec.events if t == "done"] == [s.key for s in pipe.steps]
    kinds = {a.kind for a in res.artifacts}
    assert kinds == {"musicxml", "midi", "analysis_json"}

    xml = next(a for a in res.artifacts if a.kind == "musicxml").content
    root = ET.fromstring(xml.split(b"\n", 2)[2])  # noqa: S314 - skip prolog/doctype; own output
    assert root.tag == "score-partwise"
    assert "MOCK" in root.find("work/work-title").text
    assert len(root.findall("part")) == 6


def test_mock_score_respects_member_ranges_and_polyphony():
    pipe = get_pipeline("mock", "development")
    res = pipe.run(_ctx(), Recorder())
    mid = mido.MidiFile(charset="utf-8", file=io.BytesIO(next(a for a in res.artifacts if a.kind == "midi").content))
    ens = _ensemble()
    assert len(mid.tracks) == 1 + len(ens)
    for member, track in zip(ens, mid.tracks[1:], strict=True):
        notes = [m.note for m in track if m.type == "note_on" and m.velocity > 0]
        assert notes, member.label
        assert all(member.range.min <= n <= member.range.max for n in notes), member.label
        active, peak = 0, 0
        for m in track:
            if m.type == "note_on" and m.velocity > 0:
                active += 1
            elif m.type in ("note_off", "note_on"):
                active -= 1
            peak = max(peak, active)
        assert peak <= member.max_simultaneous, member.label


def test_mock_pipeline_cancellation():
    with pytest.raises(PipelineCancelled):
        get_pipeline("mock", "development").run(_ctx(), Recorder(cancel_after=3))
