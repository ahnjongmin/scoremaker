"""Step 2 — source separation (Demucs v4 / HT-Demucs).

Model choice (see docs/AI_PIPELINE.md): ``htdemucs`` is the default (4 stems, ~1x real-time on 4 CPU cores);
``htdemucs_ft`` is ~4x slower for ~+0.3 dB SDR; ``htdemucs_6s`` adds guitar/piano stems but its piano stem is
weak (documented by the authors). Both original and stems are preserved by the caller.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .errors import AnalysisError, DependencyMissing

if TYPE_CHECKING:
    import numpy as np

_MODELS: dict[str, Any] = {}
_LOCK = threading.Lock()


@dataclass
class StemSet:
    model: str
    model_version: str
    sr: int
    stems: dict[str, np.ndarray]  # name -> (2, n) float32
    runtime_s: float
    quality: dict[str, dict[str, float]] = field(default_factory=dict)
    reconstruction_snr_db: float | None = None


def _load(name: str) -> Any:
    with _LOCK:
        if name not in _MODELS:
            try:
                from demucs.pretrained import get_model
            except ImportError as e:  # pragma: no cover - depends on install
                raise DependencyMissing("demucs") from e
            model = get_model(name)
            model.eval()
            _MODELS[name] = model
        return _MODELS[name]


def stem_quality(mix: np.ndarray, stems: dict[str, np.ndarray], sr: int) -> tuple[dict[str, dict[str, float]], float]:
    """Reference-free indicators per stem.

    - ``energy_share``: stem energy / sum of stem energies.
    - ``presence``: fraction of 100 ms frames where the stem is within 30 dB of its own loudest frame and above
      -60 dBFS (how much of the song the source actually plays).
    - ``leakage``: mean |cosine similarity| of the stem's spectral envelope with the other stems' (high = bleed).
    These are not SDR (that needs ground-truth stems); they gate downstream steps and feed note confidence.
    """
    import numpy as np

    hop = int(sr * 0.1)
    energies = {k: float(np.mean(v**2)) for k, v in stems.items()}
    total = sum(energies.values()) or 1e-12
    specs = {}
    out: dict[str, dict[str, float]] = {}
    for k, v in stems.items():
        m = v.mean(axis=0)
        n = len(m) // hop
        frames = m[: n * hop].reshape(n, hop)
        rms = np.sqrt(np.mean(frames**2, axis=1) + 1e-12)
        db = 20 * np.log10(rms)
        presence = float(np.mean((db > db.max() - 30) & (db > -60))) if n else 0.0
        spec = np.abs(np.fft.rfft(m[: min(len(m), sr * 30)], n=4096 * 4))[::16]
        specs[k] = spec / (np.linalg.norm(spec) + 1e-12)
        out[k] = {"energy_share": round(energies[k] / total, 4), "presence": round(presence, 4)}
    for k in stems:
        others = [abs(float(specs[k] @ specs[o])) for o in stems if o != k]
        out[k]["leakage"] = round(float(np.mean(others)) if others else 0.0, 4)
    recon = sum(stems.values())
    err = float(np.mean((mix - recon) ** 2))
    snr = 10 * np.log10(float(np.mean(mix**2)) / max(err, 1e-12))
    return out, round(float(snr), 2)


class DemucsSeparator:
    name = "demucs"

    def __init__(self, model: str = "htdemucs", shifts: int = 1, overlap: float = 0.25, threads: int | None = None):
        self.model_name = model
        self.shifts = shifts
        self.overlap = overlap
        self.threads = threads

    @property
    def version(self) -> str:
        try:
            from importlib.metadata import version

            return f"demucs {version('demucs')} / {self.model_name}"
        except Exception:  # noqa: BLE001
            return self.model_name

    def separate(self, stereo: np.ndarray, sr: int) -> StemSet:
        import numpy as np
        import torch

        try:
            from demucs.apply import apply_model
        except ImportError as e:  # pragma: no cover
            raise DependencyMissing("demucs") from e
        model = _load(self.model_name)
        if sr != model.samplerate:
            raise AnalysisError("SEPARATION_FAILED", f"Expected {model.samplerate} Hz input, got {sr}")
        if self.threads:
            torch.set_num_threads(self.threads)
        t0 = time.monotonic()
        wav = torch.from_numpy(np.ascontiguousarray(stereo))
        ref = wav.mean(0)
        mean, std = ref.mean(), ref.std() + 1e-8
        try:
            with torch.inference_mode():
                out = apply_model(model, ((wav - mean) / std)[None], device="cpu", shifts=self.shifts,
                                  overlap=self.overlap, split=True, progress=False)[0]  # fmt: skip
        except RuntimeError as e:
            raise AnalysisError("SEPARATION_FAILED", f"Demucs failed: {e}") from e
        out = out * std + mean
        stems = {name: out[i].numpy().astype(np.float32) for i, name in enumerate(model.sources)}
        quality, snr = stem_quality(stereo, stems, sr)
        return StemSet(
            model=self.model_name,
            model_version=self.version,
            sr=sr,
            stems=stems,
            runtime_s=round(time.monotonic() - t0, 2),
            quality=quality,
            reconstruction_snr_db=snr,
        )
