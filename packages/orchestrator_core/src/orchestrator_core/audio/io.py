"""Decoding via ffmpeg (handles mp3/wav/flac/m4a/ogg uniformly) and lossless writing via soundfile."""

from __future__ import annotations

import json
import shutil
import subprocess  # noqa: S404 - fixed argv, no shell
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .errors import AnalysisError

if TYPE_CHECKING:
    import numpy as np


def _ffmpeg(name: str = "ffmpeg") -> str:
    exe = shutil.which(name)
    if not exe:
        raise AnalysisError("FFMPEG_MISSING", f"{name} not found on PATH")
    return exe


def probe(path: Path) -> dict[str, Any]:
    """Container/stream facts from ffprobe (sample rate, channels, codec, duration)."""
    out = subprocess.run(  # noqa: S603
        [_ffmpeg("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True,
        timeout=60,
        check=False,
    )
    if out.returncode != 0:
        raise AnalysisError("CORRUPT_FILE", "ffprobe could not read the file")
    data = json.loads(out.stdout or b"{}")
    audio = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    if not audio:
        raise AnalysisError("NO_AUDIO_STREAM", "The file has no audio stream")
    s = audio[0]
    duration = float(s.get("duration") or data.get("format", {}).get("duration") or 0.0)
    return {
        "codec": s.get("codec_name"),
        "sample_rate": int(s.get("sample_rate") or 0),
        "channels": int(s.get("channels") or 0),
        "bit_rate": int(data.get("format", {}).get("bit_rate") or 0) or None,
        "duration_s": duration,
    }


def decode(path: Path, sr: int, channels: int, timeout_s: float = 300) -> np.ndarray:
    """Decode to float32 array shaped (channels, samples) at ``sr``. ffmpeg resamples with soxr when available."""
    import numpy as np

    cmd = [_ffmpeg(), "-v", "error", "-nostdin", "-i", str(path), "-vn", "-f", "f32le", "-acodec", "pcm_f32le",
           "-ac", str(channels), "-ar", str(sr), "-"]  # fmt: skip
    out = subprocess.run(cmd, capture_output=True, timeout=timeout_s, check=False)  # noqa: S603
    if out.returncode != 0 or not out.stdout:
        raise AnalysisError(
            "DECODE_FAILED", "Audio could not be decoded: " + out.stderr.decode(errors="replace")[-300:]
        )
    y = np.frombuffer(out.stdout, dtype=np.float32)
    n = len(y) // channels
    return y[: n * channels].reshape(n, channels).T.copy()


def write_audio(path: Path, y: np.ndarray, sr: int, subtype: str = "PCM_16") -> Path:
    """Write (channels, samples) or (samples,) audio. Format from suffix (.flac/.wav)."""
    import numpy as np
    import soundfile as sf

    data = y.T if y.ndim == 2 else y
    sf.write(str(path), np.clip(data, -1.0, 1.0), sr, subtype=subtype)
    return path
