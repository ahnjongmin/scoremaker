"""End-to-end audio analysis: preprocess → separate → transcribe → understand → Musical IR.

Every step records timing, adapter versions, degradations and errors. A failed optional step degrades the
result (recorded in ``provenance.adapters`` and ``errors``) instead of failing the whole analysis; only
unusable input or a failure of every transcriber fails the job.
"""

from __future__ import annotations

import hashlib
import json
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ..ir import models as ir
from .errors import AnalysisError

PIPELINE_NAME = "analysis-pipeline"
PIPELINE_VERSION = "0.1.0"
PC = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

STEPS: tuple[tuple[str, float], ...] = (
    ("preprocess", 0.05),
    ("separate", 0.40),
    ("transcribe", 0.30),
    ("rhythm", 0.08),
    ("harmony", 0.08),
    ("structure", 0.05),
    ("build_ir", 0.04),
)


class Reporter(Protocol):
    def step_started(self, key: str) -> None: ...
    def step_finished(self, key: str, metrics: dict[str, Any] | None = None) -> None: ...
    def is_cancelled(self) -> bool: ...


class Cancelled(RuntimeError):
    pass


@dataclass
class AnalysisOptions:
    separate: bool = True
    separation_model: str = "htdemucs"
    compare_models: bool = False  # run every applicable transcriber per source and store all results
    piano_model: bool = False  # add the piano-specific transcriber on instrumental input
    input_class_hint: str | None = None  # user override: "vocal_with_accomp" | "small_ensemble" | "solo_piano"


@dataclass
class OutputFile:
    kind: str  # "stem" | "ir" | "analysis_json" | "transcription_midi"
    filename: str
    path: Path
    media_type: str
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class AnalysisOutput:
    ir: ir.IRDocument
    summary: dict[str, Any]
    files: list[OutputFile]
    transcriptions: list[Any]  # list[Transcription]
    errors: list[dict[str, str]]


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def monophonic_reduce(notes: list[Any], keep: str = "lowest") -> list[Any]:
    """Collapse overlapping notes to a single line (lowest for bass, highest for melody/skyline)."""
    from dataclasses import replace

    if not notes:
        return []
    ordered = sorted(notes, key=lambda n: (n.onset_s, n.pitch if keep == "lowest" else -n.pitch))
    out: list[Any] = []
    for n in ordered:
        if out and n.onset_s < out[-1].offset_s - 0.03:
            prev = out[-1]
            better = n.pitch < prev.pitch if keep == "lowest" else n.pitch > prev.pitch
            if not better:
                if n.offset_s > prev.offset_s + 0.05:  # tail that outlives the current note
                    out.append(replace(n, onset_s=prev.offset_s))
                continue
            out[-1] = replace(prev, offset_s=max(prev.onset_s + 0.03, n.onset_s))
        out.append(n)
    return [n for n in out if n.offset_s - n.onset_s >= 0.04]


BASS_MAX_MIDI = 60  # bass line = lowest line among notes below C4


def bass_line(notes: list[Any]) -> list[Any]:
    """Bass line from a polyphonic transcription: lowest note at any time among notes below C4.

    Chosen from the Phase 2 evaluation: on the synthetic sets this beat transcribing the separated bass stem
    (stem leakage and Demucs' bass/other confusion cost more than the mix's polyphony).
    """
    return monophonic_reduce([n for n in notes if n.pitch < BASS_MAX_MIDI], keep="lowest")


def classify(quality: dict[str, dict[str, float]] | None) -> str:
    if not quality:
        return "unknown"
    v = quality.get("vocals", {})
    d = quality.get("drums", {})
    if v.get("energy_share", 0) > 0.06 and v.get("presence", 0) > 0.2:
        return "vocal_with_accomp"
    if d.get("energy_share", 0) > 0.04 and d.get("presence", 0) > 0.25:
        return "instrumental_with_accomp"
    return "small_ensemble"


def _midi_bytes(notes: list[Any], program: int = 0, name: str = "") -> bytes:
    import io

    import pretty_midi

    pm = pretty_midi.PrettyMIDI()
    inst = pretty_midi.Instrument(program=program, name=name)
    for n in notes:
        inst.notes.append(pretty_midi.Note(velocity=int(n.velocity), pitch=int(n.pitch), start=float(n.onset_s),
                                           end=float(max(n.offset_s, n.onset_s + 0.01))))  # fmt: skip
    pm.instruments.append(inst)
    buf = io.BytesIO()
    pm.write(buf)
    return buf.getvalue()


class _Recorder:
    def __init__(self, reporter: Reporter | None) -> None:
        self.reporter = reporter
        self.adapters: list[ir.AdapterRun] = []
        self.errors: list[dict[str, str]] = []
        self.step_metrics: dict[str, dict[str, Any]] = {}

    def check(self) -> None:
        if self.reporter and self.reporter.is_cancelled():
            raise Cancelled()

    def start(self, key: str) -> float:
        self.check()
        if self.reporter:
            self.reporter.step_started(key)
        return time.monotonic()

    def finish(self, key: str, t0: float, metrics: dict[str, Any]) -> None:
        metrics = {"duration_ms": int((time.monotonic() - t0) * 1000), "execution_mode": "production", **metrics}
        self.step_metrics[key] = metrics
        if self.reporter:
            self.reporter.step_finished(key, metrics)

    def adapter(self, step: str, name: str, version: str, t0: float, degraded: bool = False,
                fallback_from: str | None = None, error: str | None = None) -> None:  # fmt: skip
        self.adapters.append(ir.AdapterRun(name=name, version=version, execution_mode="production", step=step,
                                           duration_ms=int((time.monotonic() - t0) * 1000), degraded=degraded,
                                           fallback_from=fallback_from, error=error))  # fmt: skip

    def error(self, step: str, code: str, message: str, fatal: bool = False) -> None:
        self.errors.append({"step": step, "code": code, "message": message[:500], "fatal": str(fatal).lower()})


def analyze(
    path: Path,
    workdir: Path,
    *,
    options: AnalysisOptions | None = None,
    reporter: Reporter | None = None,
    asset_id: str | None = None,
    separator_factory: Callable[[str], Any] | None = None,
) -> AnalysisOutput:
    import numpy as np
    import scipy.signal

    from . import preprocess as pp
    from .io import write_audio
    from .transcription.base import Transcription
    from .transcription.compare import agreement_matrix
    from .transcription.registry import get_transcriber
    from .understanding import harmony as hm
    from .understanding import rhythm as rh
    from .understanding import structure as st

    opt = options or AnalysisOptions()
    rec = _Recorder(reporter)
    workdir.mkdir(parents=True, exist_ok=True)
    files: list[OutputFile] = []
    input_sha = _sha256_file(path)

    # 1. preprocess -------------------------------------------------------------------------------------------
    t0 = rec.start("preprocess")
    audio = pp.prepare(path)  # AnalysisError propagates: unusable input fails the job
    rec.adapter("preprocess", "ffmpeg+pyloudnorm", "ffmpeg/soxr; BS.1770", t0)
    rec.finish("preprocess", t0, {"duration_s": audio.report["duration_s"], "warnings": audio.report["warnings"],
                                  "loudness_lufs_in": audio.report["loudness_lufs_in"]})  # fmt: skip
    sr, asr = audio.sr, audio.analysis_sr
    dur = audio.duration_s
    sources: list[ir.SourceAudio] = [
        ir.SourceAudio(role="original", sha256=input_sha, asset_id=asset_id, sample_rate=audio.report["source"]
                       ["sample_rate"], channels=audio.report["source"]["channels"], duration_s=round(dur, 3)),
    ]  # fmt: skip

    # 2. separation -------------------------------------------------------------------------------------------
    t0 = rec.start("separate")
    stems: dict[str, np.ndarray] = {}
    quality: dict[str, dict[str, float]] | None = None
    sep_meta: dict[str, Any] = {"enabled": opt.separate}
    if opt.separate:
        try:
            if separator_factory:
                sep = separator_factory(opt.separation_model)
            else:
                from .separation import DemucsSeparator

                sep = DemucsSeparator(opt.separation_model)
            res = sep.separate(audio.stereo, sr)
            stems, quality = res.stems, res.quality
            sep_meta |= {"model": res.model_version, "runtime_s": res.runtime_s, "quality": res.quality,
                         "reconstruction_snr_db": res.reconstruction_snr_db}  # fmt: skip
            rec.adapter("separate", f"demucs.{res.model}", res.model_version, t0)
            for name, y in stems.items():
                fn = f"stem-{name}.flac"
                write_audio(workdir / fn, y, sr)
                files.append(OutputFile("stem", fn, workdir / fn, "audio/flac", {"stem": name}))
                sources.append(ir.SourceAudio(role="stem", stem=name, artifact_key=fn, sample_rate=sr, channels=2,
                                              duration_s=round(dur, 3), gain_db=audio.report["normalization_gain_db"],
                                              quality=res.quality.get(name)))  # fmt: skip
        except AnalysisError as e:
            rec.error("separate", e.code, e.message)
            rec.adapter("separate", f"demucs.{opt.separation_model}", "?", t0, degraded=True, error=e.code)
        except Exception as e:  # noqa: BLE001 - model runtime failure → degrade to mix-only analysis
            rec.error("separate", "SEPARATION_FAILED", f"{type(e).__name__}: {e}")
            rec.adapter("separate", f"demucs.{opt.separation_model}", "?", t0, degraded=True, error=str(e)[:200])
    input_class = opt.input_class_hint or classify(quality)
    sep_meta["input_class"] = input_class
    rec.finish("separate", t0, {k: v for k, v in sep_meta.items() if k != "quality"} | {"stems": sorted(stems)})

    def stem(name: str) -> np.ndarray | None:
        return stems.get(name)

    mix_mono_sr = audio.stereo.mean(axis=0)

    def to_asr(y: np.ndarray | None) -> np.ndarray | None:
        if y is None:
            return None
        m = y.mean(axis=0) if y.ndim == 2 else y
        return scipy.signal.resample_poly(m, asr, sr).astype(np.float32)

    def sep_quality(name: str) -> float | None:
        if not quality or name not in quality:
            return None
        q = quality[name]
        return round(float(np.clip(1.0 - q["leakage"], 0, 1)), 3)

    # 3. transcription ----------------------------------------------------------------------------------------
    t0 = rec.start("transcribe")
    plan: list[tuple[str, str, str, dict[str, Any]]] = []  # (role, source, model, kwargs)
    has = {k: bool(quality and quality.get(k, {}).get("presence", 0) > 0.05) for k in ("vocals", "bass", "other")}
    if stems and input_class in ("vocal_with_accomp", "instrumental_with_accomp"):
        if input_class == "vocal_with_accomp" and has["vocals"]:
            plan.append(("melody", "vocals", "crepe", {"fmin": 65.0, "fmax": 1400.0}))
            if opt.compare_models:
                plan.append(("melody", "vocals", "pyin", {"fmin": 65.0, "fmax": 1400.0}))
                plan.append(("melody", "vocals", "basic_pitch", {}))
        # bass: lowest line of the full-mix transcription (see bass_line); stem models kept for comparison
        plan.append(("bass", "mix", "basic_pitch", {}))
        if opt.compare_models and has["bass"]:
            plan.append(("bass", "bass", "basic_pitch", {"fmax": 500.0}))
            plan.append(("bass", "bass", "crepe", {"fmin": 33.0, "fmax": 500.0}))
        plan.append(("harmony", "other", "basic_pitch", {}))
    else:
        # ensemble / unknown / separation failed: transcribe the full mix (separation artefacts hurt here).
        # Solo piano (user hint): the piano model is primary (eval: note F1 0.98 vs 0.70 on MAESTRO) — but only on
        # the hint: on other timbres it misses most notes (0.11 on string quartets), so it is never chosen blindly.
        if input_class == "solo_piano":
            plan.append(("harmony", "mix", "piano_transcription", {}))
        plan.append(("harmony", "mix", "basic_pitch", {}))
        if opt.piano_model and input_class != "solo_piano":
            plan.append(("harmony", "mix", "piano_transcription", {}))
    sources_audio: dict[str, np.ndarray] = {"mix": mix_mono_sr}
    for k, v in stems.items():
        sources_audio[k] = v.mean(axis=0)
    transcriptions: list[Transcription] = []
    for role, src, model, kw in plan:
        rec.check()
        t1 = time.monotonic()
        try:
            tr = get_transcriber(model, **kw)
            res_t = tr.transcribe(sources_audio[src], sr, stem=src)
            res_t.params["role"] = role
            transcriptions.append(res_t)
            rec.adapter("transcribe", f"{model}@{src}", tr.version, t1)
        except AnalysisError as e:
            rec.error("transcribe", e.code, f"{model}@{src}: {e.message}")
            rec.adapter("transcribe", f"{model}@{src}", "?", t1, degraded=True, error=e.code)
        except Exception as e:  # noqa: BLE001
            rec.error("transcribe", "TRANSCRIPTION_FAILED", f"{model}@{src}: {type(e).__name__}: {e}")
            rec.adapter("transcribe", f"{model}@{src}", "?", t1, degraded=True, error=str(e)[:200])
    if not transcriptions:
        raise AnalysisError("TRANSCRIPTION_FAILED", "Every transcription model failed: "
                            + "; ".join(e["message"] for e in rec.errors if e["step"] == "transcribe"))  # fmt: skip
    # primary per role: first planned model that succeeded
    primary: dict[str, Transcription] = {}
    for tr_ in transcriptions:
        primary.setdefault(tr_.params["role"], tr_)
    for tr_ in transcriptions:
        fn = f"transcription-{tr_.params['role']}-{tr_.model}-{tr_.stem}.mid"
        (workdir / fn).write_bytes(_midi_bytes(tr_.notes, 33 if tr_.params["role"] == "bass" else 0, fn))
        files.append(OutputFile("transcription_midi", fn, workdir / fn, "audio/midi",
                                {"model": tr_.model, "stem": tr_.stem, "role": tr_.params["role"],
                                 "primary": primary[tr_.params["role"]] is tr_}))  # fmt: skip
    comparison: dict[str, Any] = {}
    by_role: dict[str, list[Transcription]] = {}
    for tr_ in transcriptions:
        by_role.setdefault(tr_.params["role"], []).append(tr_)
    for role, trs in by_role.items():
        if len(trs) > 1:
            comparison[role] = agreement_matrix(trs)
    rec.finish("transcribe", t0, {"models": [f"{t.model}@{t.stem}" for t in transcriptions],
                                  "notes": sum(len(t.notes) for t in transcriptions)})  # fmt: skip

    # 4. rhythm -----------------------------------------------------------------------------------------------
    t0 = rec.start("rhythm")
    mix_a = audio.mono
    harmonic_a = None
    if "bass" in stems and "other" in stems:
        harmonic_a = to_asr(stems["bass"] + stems["other"])
    rhy = rh.analyse_rhythm(mix_a, asr, drums=to_asr(stem("drums")), bass=to_asr(stem("bass")), harmonic=harmonic_a)
    rec.adapter("rhythm", "rhythm.librosa_dp", "librosa beat_track + accent meter v1", t0)
    rec.finish("rhythm", t0, {"bpm": rhy.bpm, "bpm_confidence": rhy.bpm_confidence, "beats_per_bar": rhy.beats_per_bar,
                              "meter_confidence": rhy.meter_confidence})  # fmt: skip

    # 5. harmony ----------------------------------------------------------------------------------------------
    t0 = rec.start("harmony")
    harm_src = harmonic_a if harmonic_a is not None else mix_a
    chords = hm.estimate_chords(harm_src, asr, rhy.beats, bass=to_asr(stem("bass")), duration_s=dur)
    key = hm.estimate_key(harm_src if "vocals" not in stems else (harm_src + to_asr(stems["vocals"])), asr, chords)
    rec.adapter("harmony", "chords.hmm_templates_v1", "chroma_cqt + 7 qualities + HMM", t0)
    rec.adapter("harmony", "key.kk_tonic_v1", "Krumhansl-Kessler + tonic chord bonus", t0)
    rec.finish("harmony", t0, {"key": key.name, "key_confidence": key.confidence, **hm.summarize_chords(chords)})

    # 6. structure --------------------------------------------------------------------------------------------
    t0 = rec.start("structure")
    try:
        sections = st.segment(mix_a, asr, rhy.beats, rhy.downbeats)
        rec.adapter("structure", "structure.laplacian_v1", "McFee&Ellis 2014 + downbeat snap", t0)
    except Exception as e:  # noqa: BLE001
        rec.error("structure", "STRUCTURE_FAILED", f"{type(e).__name__}: {e}")
        rec.adapter("structure", "structure.laplacian_v1", "?", t0, degraded=True, error=str(e)[:200])
        sections = [st.SectionSeg(0.0, round(dur, 3), "A", "other", 0.0, 0.0)]
    rec.finish("structure", t0, {"sections": len(sections)})

    # 7. IR ---------------------------------------------------------------------------------------------------
    t0 = rec.start("build_ir")
    doc = build_ir(input_sha=input_sha, input_class=input_class, duration_s=dur, rhythm=rhy, key=key, chords=chords,
                   sections=sections, primary=primary, transcriptions=transcriptions, sep_quality=sep_quality,
                   adapters=rec.adapters, sources=sources, settings=opt)  # fmt: skip
    ir_path = workdir / "analysis.ir.json"
    ir_path.write_text(doc.model_dump_json(by_alias=True), encoding="utf-8")
    files.append(
        OutputFile("ir", "analysis.ir.json", ir_path, "application/json", {"content_hash": doc.content_hash()})
    )

    notes = doc.all_notes()
    low = sum(1 for n in notes if "low_confidence" in n.flags)
    summary: dict[str, Any] = {
        "is_test_data": False,
        "pipeline": f"{PIPELINE_NAME} {PIPELINE_VERSION}",
        "input_class": input_class,
        "duration_s": round(dur, 3),
        "preprocess": audio.report,
        "separation": sep_meta,
        "analysis": {
            "bpm": rhy.bpm,
            "bpm_confidence": rhy.bpm_confidence,
            "bpm_alternatives": rhy.bpm_alternatives,
            "time_signature": f"{rhy.beats_per_bar}/4",
            "meter_confidence": rhy.meter_confidence,
            "key": key.name,
            "key_confidence": key.confidence,
            "key_alternatives": key.alternatives,
            "chords": [c.label for c in chords if c.root is not None][:64],
            "chord_summary": hm.summarize_chords(chords),
            "sections": [
                {
                    "label": s.label,
                    "function": s.function,
                    "start_s": s.start_s,
                    "end_s": s.end_s,
                    "confidence": s.confidence,
                }
                for s in sections
            ],
            "rhythm": rhy.descriptors,
        },  # fmt: skip
        "transcription": {
            "primary": {role: f"{t.model}@{t.stem}" for role, t in primary.items()},
            "results": [t.to_dict(with_notes=False) for t in transcriptions],
            "comparison": comparison,
            "ir_note_count": len(notes),
            "low_confidence_notes": low,
        },
        "confidence_calibrated": False,
        "errors": rec.errors,
        "steps": rec.step_metrics,
        "ir_content_hash": doc.content_hash(),
    }
    (workdir / "analysis-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
    files.append(OutputFile("analysis_json", "analysis-summary.json", workdir / "analysis-summary.json",
                            "application/json"))  # fmt: skip
    rec.finish("build_ir", t0, {"notes": len(notes), "low_confidence_notes": low})
    return AnalysisOutput(ir=doc, summary=summary, files=files, transcriptions=transcriptions, errors=rec.errors)


def _combine_confidence(model_prob: float, sep_q: float | None, harmonic_fit: float | None,
                        dur_stab: float) -> float:  # fmt: skip
    """Uncalibrated weighted geometric combination (docs/MUSICAL_IR_SCHEMA §7; calibration in a later phase)."""
    import math

    parts = [(max(model_prob, 1e-3), 0.55), (max(dur_stab, 1e-3), 0.15)]
    if sep_q is not None:
        parts.append((max(sep_q, 1e-3), 0.15))
    if harmonic_fit is not None:
        parts.append((max(harmonic_fit, 1e-3), 0.15))
    wsum = sum(w for _, w in parts)
    return round(math.exp(sum(w * math.log(v) for v, w in parts) / wsum), 4)


def build_ir(*, input_sha: str, input_class: str, duration_s: float, rhythm: Any, key: Any, chords: list[Any],
             sections: list[Any], primary: dict[str, Any], transcriptions: list[Any],
             sep_quality: Callable[[str], float | None], adapters: list[ir.AdapterRun], sources: list[ir.SourceAudio],
             settings: AnalysisOptions) -> ir.IRDocument:  # fmt: skip
    import bisect
    from dataclasses import asdict

    from .understanding.harmony import QUALITIES, harte_label, roman

    algo = lambda name: ir.Source(kind="algorithm", adapter=name, adapter_version=PIPELINE_VERSION)  # noqa: E731

    beats = rhythm.beats
    db_set = {round(t, 4) for t in rhythm.downbeats}
    beat_grid = []
    bar_pos = 0
    first_db = rhythm.downbeats[0] if rhythm.downbeats else None
    for t, c in zip(beats, rhythm.beat_confidence, strict=False):
        is_db = round(t, 4) in db_set
        if is_db:
            bar_pos = 1
        elif first_db is not None and t > first_db:
            bar_pos += 1
        beat_grid.append(ir.Beat(time_s=t, is_downbeat=is_db, confidence=c,
                                 beat_in_bar=bar_pos if first_db is not None and t >= first_db else None))  # fmt: skip
    measures = []
    dbs = list(rhythm.downbeats)
    if dbs and dbs[0] > 0.2:
        measures.append(ir.Measure(index=0, number="0", start_s=0.0, end_s=dbs[0], is_pickup=True))
    for i, s in enumerate(dbs):
        e = dbs[i + 1] if i + 1 < len(dbs) else duration_s
        measures.append(ir.Measure(index=len(measures), number=str(i + 1), start_s=s, end_s=e,
                                   length=(rhythm.beats_per_bar, 1)))  # fmt: skip
    m_starts = [m.start_s for m in measures]

    def measure_at(t: float) -> int | None:
        if not measures:
            return None
        return max(0, bisect.bisect_right(m_starts, t + 1e-6) - 1)

    chord_events = []
    for c in chords:
        r, f = roman(c, key)
        chord_events.append(ir.ChordEvent(
            time_s=c.start_s, end_s=c.end_s, root=PC[c.root] if c.root is not None else None, quality=c.quality,
            bass=PC[c.bass] if c.bass is not None else None, roman=r, function=f, label=harte_label(c),
            confidence=c.confidence, source=algo("chords.hmm_templates_v1"), alternatives=c.alternatives))  # fmt: skip
    c_starts = [c.time_s for c in chord_events]

    def chord_at(t: float) -> tuple[ir.ChordEvent | None, Any]:
        i = bisect.bisect_right(c_starts, t + 1e-6) - 1
        if 0 <= i < len(chord_events):
            return chord_events[i], chords[i]
        return None, None

    parts: list[ir.Part] = []
    layers: list[ir.MusicalLayer] = []
    role_to_layer = {"melody": "melody", "bass": "bass", "harmony": "harmony"}
    for role, tr in primary.items():
        notes_src = tr.notes
        if role == "bass":
            notes_src = bass_line(notes_src) if tr.stem == "mix" else monophonic_reduce(notes_src, keep="lowest")
        src = ir.Source(kind="model", adapter=tr.model, adapter_version=tr.model_version,
                        stem=tr.stem if tr.stem in ("mix", "vocals", "drums", "bass", "other", "piano", "guitar")
                        else None)  # fmt: skip
        sq = sep_quality(tr.stem) if tr.stem != "mix" else None
        notes = []
        for n in sorted(notes_src, key=lambda n: (n.onset_s, n.pitch)):
            ce, cseg = chord_at(n.onset_s)
            tone, hfit = None, None
            if cseg is not None and cseg.root is not None:
                iv = (n.pitch - cseg.root) % 12
                ivs = QUALITIES[cseg.quality]
                tone = {0: "root", 3: "3rd", 4: "3rd", 7: "5th", 6: "5th", 5: "5th", 10: "7th", 11: "7th"}.get(iv)
                tone = tone if iv in ivs else ("tension" if iv in (2, 9) else "non_chord")
                hfit = 1.0 if iv in ivs else (0.7 if iv in (2, 9) else 0.45)
            dstab = min(1.0, (n.offset_s - n.onset_s) / 0.12)
            conf = _combine_confidence(n.confidence, sq, hfit, dstab)
            flags = ["low_confidence"] if conf < 0.4 else []
            notes.append(ir.Note(
                pitch=ir.Pitch(midi=n.pitch, cents=n.cents), start_s=round(n.onset_s, 4),
                duration_s=round(max(n.offset_s - n.onset_s, 1e-3), 4), velocity=max(1, min(127, n.velocity)),
                role=role, chord_id=ce.id if ce else None, chord_tone=tone, confidence=conf,
                confidence_detail=ir.ConfidenceDetail(model_prob=round(n.confidence, 4), separation_quality=sq,
                                                      harmonic_fit=hfit, duration_stability=round(dstab, 3)),
                source=src, flags=flags))  # fmt: skip
        name = {"melody": "Melody", "bass": "Bass", "harmony": "Harmony"}.get(role, role) + f" ({tr.stem})"
        part = ir.Part(name=name, source_stem=src.stem, transcriber=tr.model, voices=[ir.Voice(number=1, role=role,
                       events=notes)], midi_program=33 if role == "bass" else 0)  # fmt: skip
        parts.append(part)
        if notes:
            layers.append(ir.MusicalLayer(kind=role_to_layer.get(role, "harmony"), part_id=part.id,
                                          note_ids=[n.id for n in notes],
                                          confidence=round(sum(n.confidence for n in notes) / len(notes), 4),
                                          source=src))  # fmt: skip
    # instrumental input: derive a melody layer (skyline) from the harmony part
    if "melody" not in primary and "harmony" in primary and parts:
        hp = next(p for p in parts if p.voices[0].role == "harmony")
        sky = monophonic_reduce(primary["harmony"].notes, keep="highest")
        sky_keys = {(round(n.onset_s, 4), n.pitch) for n in sky}
        ids = [n.id for n in hp.voices[0].events if (n.start_s, n.pitch.midi) in sky_keys]
        if ids:
            confs = [n.confidence for n in hp.voices[0].events if n.id in set(ids)]
            layers.append(ir.MusicalLayer(kind="melody", part_id=hp.id, note_ids=ids,
                                          confidence=round(0.6 * sum(confs) / len(confs), 4),
                                          source=algo("melody.skyline_v1")))  # fmt: skip

    # ensemble / mix-only input: derive a bass layer (lowest line below C4) from the harmony part
    if "bass" not in primary and "harmony" in primary and parts:
        hp = next(p for p in parts if p.voices[0].role == "harmony")
        low_keys = {(round(n.onset_s, 4), n.pitch) for n in bass_line(primary["harmony"].notes)}
        ids = [n.id for n in hp.voices[0].events if (n.start_s, n.pitch.midi) in low_keys]
        if ids:
            confs = [n.confidence for n in hp.voices[0].events if n.id in set(ids)]
            layers.append(ir.MusicalLayer(kind="bass", part_id=hp.id, note_ids=ids,
                                          confidence=round(0.6 * sum(confs) / len(confs), 4),
                                          source=algo("bass.lowest_line_v1")))  # fmt: skip

    sect = []
    for s in sections:
        fn = s.function if s.function in ("intro", "verse", "chorus", "outro") else "other"
        sect.append(ir.Section(label=s.label, function=fn, function_confidence=s.function_confidence,
                               start_measure=measure_at(s.start_s), end_measure=measure_at(s.end_s - 1e-3),
                               start_s=s.start_s, end_s=s.end_s, similarity_group=s.label, confidence=s.confidence,
                               source=algo("structure.laplacian_v1")))  # fmt: skip
    settings_hash = hashlib.sha256(json.dumps(asdict(settings), sort_keys=True).encode()).hexdigest()[:16]
    return ir.IRDocument(
        provenance=ir.Provenance(pipeline_version=f"{PIPELINE_NAME} {PIPELINE_VERSION}", input_sha256=input_sha,
                                 input_kind="audio", input_class=input_class if input_class in (
                                     "solo_piano", "monophonic", "vocal_with_accomp", "small_ensemble",
                                     "large_ensemble", "instrumental_with_accomp") else "unknown",
                                 adapters=adapters, execution_mode="production", sources=sources,
                                 settings_hash=settings_hash),
        **{"global": ir.GlobalInfo(
            duration_s=round(duration_s, 3),
            tempo_map=[ir.TempoEvent(time_s=0.0, bpm=rhythm.bpm, confidence=rhythm.bpm_confidence,
                                     source=algo("rhythm.librosa_dp"))],
            beat_grid=beat_grid,
            time_signatures=[ir.TimeSignatureEvent(measure_index=0, time_s=0.0, numerator=rhythm.beats_per_bar,
                                                   denominator=4, confidence=rhythm.meter_confidence,
                                                   source=algo("rhythm.accent_meter_v1"))],
            key_map=[ir.KeyEvent(time_s=0.0, tonic=key.name.split()[0], mode=key.mode, fifths=key.fifths,
                                 confidence=key.confidence, source=algo("key.kk_tonic_v1"),
                                 alternatives=key.alternatives)],
            measures=measures, sections=sect, chords=chord_events)},
        parts=parts, layers=layers,
        diagnostics={"transcriptions": {f"{t.model}@{t.stem}": t.stats() for t in transcriptions}},
    )  # fmt: skip


def format_exc_short(e: BaseException) -> str:
    return "".join(traceback.format_exception_only(type(e), e)).strip()[:500]
