"""Spotify Basic Pitch (ICASSP 2022), ONNX backend. Instrument-agnostic polyphonic transcription."""

from __future__ import annotations

import tempfile
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from ..errors import DependencyMissing
from .base import NoteEvent, Transcription, pkg_version

if TYPE_CHECKING:
    import numpy as np

_MODEL: Any = None
_LOCK = threading.Lock()


def _model() -> Any:
    global _MODEL
    with _LOCK:
        if _MODEL is None:
            try:
                from basic_pitch import ICASSP_2022_MODEL_PATH
                from basic_pitch.inference import Model
            except ImportError as e:  # pragma: no cover
                raise DependencyMissing("basic-pitch") from e
            _MODEL = Model(ICASSP_2022_MODEL_PATH)
        return _MODEL


class BasicPitchTranscriber:
    name = "basic_pitch"
    kind: Literal["polyphonic", "monophonic"] = "polyphonic"

    def __init__(self, onset_threshold: float = 0.5, frame_threshold: float = 0.3, min_note_ms: float = 58.0,
                 fmin: float | None = None, fmax: float | None = None, melodia_trick: bool = True):  # fmt: skip
        self.params = {"onset_threshold": onset_threshold, "frame_threshold": frame_threshold,
                       "minimum_note_length": min_note_ms, "minimum_frequency": fmin, "maximum_frequency": fmax,
                       "melodia_trick": melodia_trick}  # fmt: skip

    @property
    def version(self) -> str:
        return f"basic-pitch {pkg_version('basic-pitch')} (icassp_2022, onnx)"

    def transcribe(self, audio: np.ndarray, sr: int, stem: str = "mix") -> Transcription:
        import logging

        from basic_pitch.inference import predict

        from ..io import write_audio

        logging.getLogger("root").setLevel(logging.ERROR)  # basic-pitch warns about absent TF backends
        mono = audio.mean(axis=0) if audio.ndim == 2 else audio
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory() as td:
            p = write_audio(Path(td) / "in.wav", mono, sr, subtype="FLOAT")
            _, _, events = predict(str(p), _model(), **self.params)
        notes = [
            NoteEvent(
                pitch=int(p),
                onset_s=float(s),
                offset_s=float(e),
                velocity=max(1, min(127, round(127 * a))),
                confidence=float(min(1.0, max(0.0, a))),
            )  # fmt: skip
            for s, e, p, a, _ in events
        ]
        notes.sort(key=lambda n: (n.onset_s, n.pitch))
        return Transcription(self.name, self.version, "polyphonic", stem, notes, round(time.monotonic() - t0, 2),
                             dict(self.params))  # fmt: skip
