"""Step 1 — audio processing: validation, resampling, channel handling, loudness normalisation, segmentation.

The uploaded original is never modified; analysis works on derived arrays and records every transformation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .errors import AnalysisError
from .io import decode, probe

if TYPE_CHECKING:
    import numpy as np

MODEL_SR = 44100  # Demucs / stem storage
ANALYSIS_SR = 22050  # beat/key/chord/structure features
TARGET_LUFS = -16.0
MIN_DURATION_S = 1.0


@dataclass
class Segment:
    start_s: float
    end_s: float
    kind: str  # "content" | "silence"


@dataclass
class PreparedAudio:
    stereo: np.ndarray  # (2, n) float32 @ MODEL_SR, loudness-normalised
    mono: np.ndarray  # (n,) float32 @ ANALYSIS_SR, derived from ``stereo``
    sr: int
    analysis_sr: int
    report: dict[str, Any] = field(default_factory=dict)
    segments: list[Segment] = field(default_factory=list)

    @property
    def duration_s(self) -> float:
        return self.stereo.shape[1] / self.sr


def _db(x: float) -> float:
    import math

    return 20 * math.log10(max(x, 1e-12))


def _segments(mono: np.ndarray, sr: int, thresh_db: float = -45.0, min_silence_s: float = 1.0) -> list[Segment]:
    """Split into content/silence regions (frame RMS relative to the track's peak RMS)."""
    import librosa
    import numpy as np

    hop = 512
    rms = librosa.feature.rms(y=mono, frame_length=2048, hop_length=hop)[0]
    ref = float(rms.max()) or 1e-9
    silent = 20 * np.log10(np.maximum(rms, 1e-12) / ref) < thresh_db
    times = librosa.frames_to_time(np.arange(len(rms) + 1), sr=sr, hop_length=hop)
    total = len(mono) / sr
    out: list[Segment] = []
    start = 0
    for i in range(1, len(silent) + 1):
        if i == len(silent) or silent[i] != silent[start]:
            kind = "silence" if silent[start] else "content"
            s, e = float(times[start]), float(min(times[i], total))
            if kind == "silence" and e - s < min_silence_s and out:
                kind = "content"  # short gaps are part of the music
            if out and out[-1].kind == kind:
                out[-1].end_s = e
            else:
                out.append(Segment(s, e, kind))
            start = i
    return out


def prepare(path: Path) -> PreparedAudio:
    """Decode, inspect and normalise. Raises AnalysisError with a stable code for unusable input."""
    import numpy as np
    import pyloudnorm
    import scipy.signal

    info = probe(path)
    raw = decode(path, sr=MODEL_SR, channels=2)
    if raw.shape[1] < MIN_DURATION_S * MODEL_SR:
        raise AnalysisError("DURATION_TOO_SHORT", "Audio is shorter than 1 second")
    if not np.isfinite(raw).all():
        raise AnalysisError("CORRUPT_FILE", "Decoded audio contains invalid samples")

    peak = float(np.abs(raw).max())
    if peak < 1e-4:
        raise AnalysisError("SILENT_AUDIO", "The audio is silent")

    # Channel analysis (decoded as stereo; mono sources come out as two identical channels)
    left, right = raw[0], raw[1]
    if info["channels"] == 1 or np.allclose(left, right, atol=1e-6):
        corr, layout = 1.0, "mono"
    else:
        corr = float(np.corrcoef(left, right)[0, 1])
        layout = "stereo" if corr > -0.3 else "stereo_phase_issue"
    clip_ratio = float(np.mean(np.abs(raw) >= 0.999))
    dc = float(np.abs(raw.mean(axis=1)).max())
    raw = raw - raw.mean(axis=1, keepdims=True)

    meter = pyloudnorm.Meter(MODEL_SR)
    loudness_in = float(meter.integrated_loudness(raw.T))
    gain_db = 0.0
    if np.isfinite(loudness_in):
        gain_db = TARGET_LUFS - loudness_in
    # never push peaks past -1 dBFS
    gain_db = min(gain_db, -1.0 - _db(float(np.abs(raw).max())))
    stereo = (raw * (10 ** (gain_db / 20))).astype(np.float32)

    # phase-cancelling stereo would erase centre content in a mono sum: fall back to the left channel
    mono_src = stereo[0] if layout == "stereo_phase_issue" else stereo.mean(axis=0)
    mono = scipy.signal.resample_poly(mono_src, ANALYSIS_SR, MODEL_SR).astype(np.float32)

    segs = _segments(mono, ANALYSIS_SR)
    content = [s for s in segs if s.kind == "content"]
    warnings: list[str] = []
    if clip_ratio > 0.001:
        warnings.append("CLIPPING")
    if layout == "stereo_phase_issue":
        warnings.append("STEREO_PHASE_INVERTED")
    if info["sample_rate"] and info["sample_rate"] < 22050:
        warnings.append("LOW_SAMPLE_RATE")
    if info.get("bit_rate") and info["codec"] in ("mp3", "aac") and info["bit_rate"] < 128_000:
        warnings.append("LOW_BITRATE")

    report = {
        "source": info,
        "decoded_sr": MODEL_SR,
        "analysis_sr": ANALYSIS_SR,
        "channel_layout": layout,
        "stereo_correlation": round(corr, 4),
        "peak_dbfs": round(_db(peak), 2),
        "clipping_ratio": round(clip_ratio, 6),
        "dc_offset": round(dc, 6),
        "loudness_lufs_in": round(loudness_in, 2) if np.isfinite(loudness_in) else None,
        "normalization_gain_db": round(gain_db, 2),
        "target_lufs": TARGET_LUFS,
        "duration_s": round(stereo.shape[1] / MODEL_SR, 3),
        "content_start_s": round(content[0].start_s, 3) if content else 0.0,
        "content_end_s": round(content[-1].end_s, 3) if content else 0.0,
        "warnings": warnings,
    }
    return PreparedAudio(stereo=stereo, mono=mono, sr=MODEL_SR, analysis_sr=ANALYSIS_SR, report=report, segments=segs)
