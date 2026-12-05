"""ByteDance high-resolution piano transcription (Kong et al., 2021). Piano-only; strong on solo piano audio.

Weights (~165 MB) are fetched once from Zenodo into ``~/piano_transcription_inference_data``.
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any, Literal

from ..errors import AnalysisError, DependencyMissing
from .base import NoteEvent, Transcription, pkg_version

if TYPE_CHECKING:
    import numpy as np

_MODEL: Any = None
_LOCK = threading.Lock()
SR = 16000
FPS = 100


def _model() -> Any:
    global _MODEL
    with _LOCK:
        if _MODEL is None:
            try:
                from piano_transcription_inference import PianoTranscription
            except ImportError as e:  # pragma: no cover
                raise DependencyMissing("piano_transcription_inference") from e
            try:
                _MODEL = PianoTranscription(device="cpu", checkpoint_path=None)
            except Exception as e:  # noqa: BLE001 - weights download / load
                raise AnalysisError("MODEL_LOAD_FAILED", f"Piano transcription model unavailable: {e}") from e
        return _MODEL


class PianoTranscriber:
    name = "piano_transcription"
    kind: Literal["polyphonic", "monophonic"] = "polyphonic"

    @property
    def version(self) -> str:
        return f"piano_transcription_inference {pkg_version('piano_transcription_inference')} (note_F1=0.9677)"

    def transcribe(self, audio: np.ndarray, sr: int, stem: str = "mix") -> Transcription:
        import os
        import tempfile

        import numpy as np
        import scipy.signal

        mono = audio.mean(axis=0) if audio.ndim == 2 else audio
        y = scipy.signal.resample_poly(mono, SR, sr).astype(np.float32) if sr != SR else mono.astype(np.float32)
        t0 = time.monotonic()
        fd, midi_path = tempfile.mkstemp(suffix=".mid")
        os.close(fd)
        try:
            res = _model().transcribe(y, midi_path)
        finally:
            os.unlink(midi_path)
        frames = res["output_dict"]["frame_output"]  # (T, 88)
        notes = []
        for ev in res["est_note_events"]:
            on, off, p = float(ev["onset_time"]), float(ev["offset_time"]), int(ev["midi_note"])
            a, b = int(on * FPS), max(int(on * FPS) + 1, int(off * FPS))
            k = p - 21
            conf = float(np.mean(frames[a:b, k])) if 0 <= k < 88 and a < len(frames) else 0.5
            notes.append(NoteEvent(pitch=p, onset_s=on, offset_s=off, velocity=int(ev["velocity"]),
                                   confidence=round(min(1.0, max(0.0, conf)), 4)))  # fmt: skip
        notes.sort(key=lambda n: (n.onset_s, n.pitch))
        return Transcription(self.name, self.version, "polyphonic", stem, notes, round(time.monotonic() - t0, 2), {})
