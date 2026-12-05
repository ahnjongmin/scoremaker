"""Audio analysis unit tests on synthesized signals with known answers. Skipped without the ``audio`` extra."""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not all(importlib.util.find_spec(m) for m in ("numpy", "librosa", "soundfile", "pyloudnorm"))
    or shutil.which("ffmpeg") is None,
    reason="audio extra / ffmpeg not installed",
)

SR = 22050


def tone(midis, dur=0.5, sr=SR, amp=0.3, harmonics=3):
    import numpy as np

    out = []
    for m in midis:
        t = np.arange(int(dur * sr)) / sr
        f = 440 * 2 ** ((m - 69) / 12)
        y = sum((amp / k) * np.sin(2 * np.pi * f * k * t) for k in range(1, harmonics + 1))
        env = np.minimum(1, np.minimum(t / 0.01, (dur - t) / 0.03))
        out.append(y * env)
    return np.concatenate(out).astype(np.float32)


def chord_audio(chords, dur=1.0, sr=SR):
    import numpy as np

    parts = []
    for root, ivs in chords:
        parts.append(sum(tone([root + 12 + i], dur, sr, amp=0.15) for i in ivs) + tone([root], dur, sr, amp=0.2))
    return np.concatenate(parts).astype(np.float32)


def test_preprocess_report_and_normalisation(tmp_path):
    import numpy as np
    import soundfile as sf
    from orchestrator_core.audio.errors import AnalysisError
    from orchestrator_core.audio.preprocess import TARGET_LUFS, prepare

    y = np.concatenate([np.zeros(SR), 0.05 * tone([60, 64, 67], 1.0), np.zeros(2 * SR)])
    p = tmp_path / "in.wav"
    sf.write(p, y, SR)
    a = prepare(p)
    r = a.report
    assert a.sr == 44100 and a.stereo.shape[0] == 2
    assert r["channel_layout"] == "mono" and r["source"]["sample_rate"] == SR
    assert abs(r["duration_s"] - len(y) / SR) < 0.02
    assert 0.8 < r["content_start_s"] < 1.2 and 3.8 < r["content_end_s"] < 4.3
    assert r["normalization_gain_db"] > 0  # quiet input is raised …
    assert float(np.abs(a.stereo).max()) <= 10 ** (-1 / 20) + 1e-3  # … but never past -1 dBFS
    assert r["target_lufs"] == TARGET_LUFS
    kinds = [s.kind for s in a.segments]
    assert kinds[0] == "silence" and "content" in kinds

    sf.write(tmp_path / "silent.wav", np.zeros(SR * 2), SR)
    with pytest.raises(AnalysisError) as e:
        prepare(tmp_path / "silent.wav")
    assert e.value.code == "SILENT_AUDIO"
    (tmp_path / "junk.wav").write_bytes(b"RIFF....WAVEjunk")
    with pytest.raises(AnalysisError):
        prepare(tmp_path / "junk.wav")


def test_f0_segmentation_recovers_melody():
    import numpy as np
    from orchestrator_core.audio.transcription.monophonic import f0_to_notes

    seq = [60, 62, 64, 65, 67, 65, 64, 62]
    hop = 0.01
    times = np.arange(int(len(seq) * 0.4 / hop)) * hop
    f0 = np.array([440 * 2 ** ((seq[min(int(t / 0.4), len(seq) - 1)] - 69) / 12) for t in times])
    f0 *= 2 ** (0.2 * np.sin(2 * np.pi * 5.5 * times) / 12)  # ±20 cent vibrato
    vp = np.ones_like(times)
    vp[(times % 0.4) > 0.37] = 0.0  # short breaths between notes
    audio = tone(seq, 0.4, 16000)
    notes = f0_to_notes(times, f0, vp, audio, 16000)
    assert [n.pitch for n in notes] == seq
    assert all(abs(n.onset_s - i * 0.4) < 0.03 for i, n in enumerate(notes))


def test_note_metrics_and_reduction():
    from orchestrator_core.audio.analyze import monophonic_reduce
    from orchestrator_core.audio.transcription.base import NoteEvent
    from orchestrator_core.audio.transcription.compare import note_metrics

    ref = [NoteEvent(60 + i, i * 0.5, i * 0.5 + 0.4, 80, 1.0) for i in range(8)]
    est = [NoteEvent(n.pitch, n.onset_s + 0.02, n.offset_s, 80, 0.9) for n in ref[:6]] + [
        NoteEvent(90, 1.0, 1.2, 80, 0.5)
    ]
    m = note_metrics(ref, est)
    assert m["recall"] == 0.75 and abs(m["precision"] - 6 / 7) < 1e-3
    octave = [NoteEvent(n.pitch + 12, n.onset_s, n.offset_s, 80, 1) for n in ref]
    assert note_metrics(ref, octave)["f1"] == 0.0 and note_metrics(ref, octave)["onset_f1"] == 1.0
    chordy = [NoteEvent(48, 0, 1, 80, 1), NoteEvent(64, 0, 1, 80, 1), NoteEvent(67, 0.5, 1, 80, 1)]
    assert [n.pitch for n in monophonic_reduce(chordy, "lowest")] == [48]
    assert [n.pitch for n in monophonic_reduce(chordy, "highest")] == [64, 67]


def test_chords_and_key_on_synthetic_progression():
    from orchestrator_core.audio.understanding.harmony import estimate_chords, estimate_key, roman

    # I–vi–IV–V7 in G major, 2 s each, beats every 0.5 s
    prog = [(55, [0, 4, 7]), (52, [0, 3, 7]), (48, [0, 4, 7]), (50, [0, 4, 7, 10])]
    y = chord_audio(prog * 2, dur=2.0)
    beats = [i * 0.5 for i in range(1, int(len(y) / SR / 0.5))]
    segs = estimate_chords(y, SR, beats)
    voiced = [s for s in segs if s.root is not None]
    labels = [s.label for s in voiced]
    # root + maj/min must be right; the 7th of D7 is weak in this voicing and may be reported as D:maj
    assert labels[:3] == ["G:maj", "E:min", "C:maj"] and labels[3] in ("D:7", "D:maj"), labels
    assert all(0 <= s.confidence <= 1 for s in segs)
    key = estimate_key(y, SR, segs)
    assert key.name == "G major" and key.fifths == 1
    assert roman(voiced[3], key)[0] in ("V", "V7")


def test_rhythm_on_click_track():
    import numpy as np
    from orchestrator_core.audio.understanding.rhythm import analyse_rhythm

    bpm, beats_per_bar, n_bars = 100.0, 3, 16
    spb = 60 / bpm
    y = np.zeros(int(SR * spb * beats_per_bar * n_bars + SR))
    click = tone([84], 0.04, SR, amp=0.5)
    accent = tone([72], 0.06, SR, amp=0.9)
    for k in range(beats_per_bar * n_bars):
        s = int(k * spb * SR)
        c = accent if k % beats_per_bar == 0 else click
        y[s : s + len(c)] += c
    r = analyse_rhythm(y.astype(np.float32), SR)
    assert abs(r.bpm - bpm) / bpm < 0.03
    assert r.beats_per_bar == 3
    assert abs(r.downbeats[0] % (spb * 3)) < 0.06 or abs(r.downbeats[0] % (spb * 3) - spb * 3) < 0.06


def test_ir_invariants():
    from orchestrator_core.ir import models as ir
    from pydantic import ValidationError

    src = ir.Source(kind="model", adapter="x")
    n1 = ir.Note(pitch=ir.Pitch(midi=60), start_s=1.0, duration_s=0.5, confidence=0.9, source=src)
    n0 = ir.Note(pitch=ir.Pitch(midi=62), start_s=0.0, duration_s=0.5, confidence=0.9, source=src)
    with pytest.raises(ValidationError):
        ir.Voice(number=1, events=[n1, n0])  # unsorted
    with pytest.raises(ValidationError):
        ir.Note(pitch=ir.Pitch(midi=60), start_s=0, duration_s=0.1, confidence=1.5, source=src)
    with pytest.raises(ValidationError):
        ir.GlobalInfo(duration_s=1, tempo_map=[ir.TempoEvent(time_s=0.5, bpm=120, confidence=1, source=src)],
                      beat_grid=[], time_signatures=[], key_map=[], measures=[], sections=[], chords=[])  # fmt: skip


HAS_ML = all(importlib.util.find_spec(m) for m in ("torch", "demucs", "basic_pitch", "torchcrepe"))


@pytest.mark.skipif(not HAS_ML, reason="ML models not installed")
def test_analyze_end_to_end(tmp_path: Path):
    """Full pipeline with real Demucs + Basic Pitch on a short synthetic progression with a melody."""
    import json

    import numpy as np
    import soundfile as sf
    from orchestrator_core.audio.analyze import STEPS, AnalysisOptions, analyze
    from orchestrator_core.ir import IRDocument

    prog = [(48, [0, 4, 7]), (45, [0, 3, 7]), (41, [0, 4, 7]), (43, [0, 4, 7])]
    y = chord_audio(prog * 2, dur=1.2) * 0.6
    mel = tone([72, 76, 79, 76, 72, 69, 65, 67] * 1, 1.2, SR, amp=0.25)
    y[: len(mel)] += mel[: len(y)]
    p = tmp_path / "song.wav"
    sf.write(p, y, SR)

    events = []

    class Rep:
        def step_started(self, k):
            events.append(("start", k))

        def step_finished(self, k, m=None):
            events.append(("done", k))
            assert m and m["execution_mode"] == "production"

        def is_cancelled(self):
            return False

    out = analyze(p, tmp_path / "out", options=AnalysisOptions(compare_models=True), reporter=Rep())
    assert [k for e, k in events if e == "done"] == [k for k, _ in STEPS]
    doc = IRDocument.model_validate_json((tmp_path / "out" / "analysis.ir.json").read_text())
    assert doc.provenance.execution_mode == "production" and doc.provenance.sources[0].role == "original"
    assert {s.stem for s in doc.provenance.sources if s.role == "stem"} == {"vocals", "drums", "bass", "other"}
    assert doc.all_notes() and all(0 <= n.confidence <= 1 for n in doc.all_notes())
    assert doc.global_.key_map[0].tonic in ("C", "A")  # C major / A minor share the material
    s = out.summary
    assert s["is_test_data"] is False and s["confidence_calibrated"] is False
    assert json.loads((tmp_path / "out" / "analysis-summary.json").read_text())["ir_content_hash"] == doc.content_hash()
    kinds = {f.kind for f in out.files}
    assert kinds == {"stem", "ir", "analysis_json", "transcription_midi"}
    assert np.isfinite(s["separation"]["reconstruction_snr_db"])


def test_analyze_degrades_when_separation_fails(tmp_path: Path):
    import soundfile as sf
    from orchestrator_core.audio.analyze import AnalysisOptions, analyze

    if not HAS_ML:
        pytest.skip("ML models not installed")

    class Broken:
        def separate(self, *a, **k):
            raise RuntimeError("out of memory")

    p = tmp_path / "s.wav"
    sf.write(p, chord_audio([(48, [0, 4, 7]), (43, [0, 4, 7])] * 2, dur=1.0), SR)
    out = analyze(p, tmp_path / "o", options=AnalysisOptions(), separator_factory=lambda _m: Broken())
    assert out.errors and out.errors[0]["code"] == "SEPARATION_FAILED"
    assert any(a.degraded for a in out.ir.provenance.adapters if a.step == "separate")
    assert out.summary["transcription"]["primary"]["harmony"] == "basic_pitch@mix"
    assert out.ir.all_notes()
