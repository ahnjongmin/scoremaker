"""Monophonic melody/bass transcription from an f0 contour: CREPE (neural) and pYIN (probabilistic, no weights).

The f0 → note segmentation is shared so the two pitch trackers can be compared fairly.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Literal

from ..errors import DependencyMissing
from .base import NoteEvent, Transcription, pkg_version

if TYPE_CHECKING:
    import numpy as np


def f0_to_notes(
    times: np.ndarray,
    f0: np.ndarray,
    voiced_p: np.ndarray,
    audio: np.ndarray,
    sr: int,
    *,
    voicing_threshold: float = 0.5,
    min_note_s: float = 0.06,
    max_gap_s: float = 0.03,
    onset_split: bool = False,
    change_s: float = 0.10,
    smooth_s: float = 0.11,
) -> list[NoteEvent]:
    """Segment a frame-wise f0 track into notes.

    1. Frames are voiced when periodicity ≥ threshold and the frame is not near-silent.
    2. Pitch is median-smoothed in MIDI space; a new note starts when the rounded pitch changes and stays
       changed for ≥ 3 frames, or after an unvoiced gap longer than ``max_gap_s``.
    3. Optionally, repeated notes of the same pitch are split at detected energy onsets (re-articulations).

    Defaults were chosen on 30 vocadito clips disjoint from the 10 evaluation clips (docs/EVAL_REPORT_PHASE2.md):
    note F1 0.50 → 0.56 on the tuning split. Onset splitting hurt sung legato and is off by default.
    """
    import librosa
    import numpy as np
    import scipy.ndimage

    if len(times) < 2:
        return []
    hop_s = float(times[1] - times[0])
    change_frames = max(1, int(round(change_s / hop_s)))
    smooth_frames = max(1, int(round(smooth_s / hop_s))) | 1  # odd window
    rms = librosa.feature.rms(y=audio, frame_length=2048, hop_length=max(1, int(round(hop_s * sr))))[0]
    rms = np.interp(np.arange(len(times)), np.linspace(0, len(times) - 1, len(rms)), rms)
    loud = 20 * np.log10(np.maximum(rms, 1e-9) / (rms.max() + 1e-9)) > -40
    with np.errstate(divide="ignore", invalid="ignore"):
        midi = 69 + 12 * np.log2(np.where(f0 > 0, f0, np.nan) / 440.0)
    voiced = (voiced_p >= voicing_threshold) & loud & np.isfinite(midi)
    midi = np.where(voiced, midi, np.nan)
    filled = np.where(np.isfinite(midi), midi, 0.0)
    smooth = scipy.ndimage.median_filter(filled, size=smooth_frames)
    smooth = np.where(voiced, smooth, np.nan)

    onset_frames: set[int] = set()
    if onset_split:
        on = librosa.onset.onset_detect(y=audio, sr=sr, hop_length=512, units="time", backtrack=False)
        onset_frames = {int(round(t / hop_s)) for t in on}

    notes: list[NoteEvent] = []
    gap_frames = max(1, int(round(max_gap_s / hop_s)))
    cur: list[int] = []

    def flush() -> None:
        if not cur:
            return
        idx = np.array(cur)
        dur = (idx[-1] - idx[0] + 1) * hop_s
        if dur >= min_note_s:
            vals = midi[idx][np.isfinite(midi[idx])]
            if len(vals):
                med = float(np.median(vals))
                pitch = int(round(med))
                level = float(np.sqrt(np.mean(rms[idx] ** 2)))
                vel = int(np.clip(40 + 87 * (1 + 20 * np.log10(max(level, 1e-9) / (rms.max() + 1e-9)) / 40), 1, 127))
                notes.append(NoteEvent(pitch=pitch, onset_s=float(times[idx[0]]),
                                       offset_s=float(times[idx[-1]] + hop_s), velocity=vel,
                                       confidence=round(float(np.mean(voiced_p[idx])), 4),
                                       cents=round((med - pitch) * 100, 1)))  # fmt: skip
        cur.clear()

    last_voiced = -10_000
    pending: list[int] = []  # frames at a different pitch awaiting confirmation
    for i in range(len(times)):
        if not voiced[i]:
            if i - last_voiced > gap_frames:
                cur.extend(pending)
                pending.clear()
                flush()
            continue
        p = int(round(smooth[i])) if np.isfinite(smooth[i]) else None
        if p is None:
            continue
        cur_p = int(round(float(np.nanmedian(smooth[cur])))) if cur else p
        reartic = onset_split and i in onset_frames and cur and p == cur_p and len(cur) * hop_s >= min_note_s
        if cur and (i - last_voiced > gap_frames or reartic):
            cur.extend(pending)
            pending.clear()
            flush()
        if cur and p != cur_p:
            pending.append(i)
            if len(pending) >= change_frames:
                flush()
                cur.extend(pending)
                pending.clear()
        else:
            cur.extend(pending)
            pending.clear()
            cur.append(i)
        last_voiced = i
    cur.extend(pending)
    flush()
    return notes


class CrepeTranscriber:
    """torchcrepe ("tiny" by default: ~15x faster than "full" on CPU; Viterbi decoding). Weights ship with it."""

    name = "crepe"
    kind: Literal["polyphonic", "monophonic"] = "monophonic"

    def __init__(self, fmin: float = 50.0, fmax: float = 1500.0, model: str = "tiny", voicing_threshold: float = 0.5):
        self.fmin, self.fmax, self.model, self.voicing_threshold = fmin, fmax, model, voicing_threshold

    @property
    def version(self) -> str:
        return f"torchcrepe {pkg_version('torchcrepe')} ({self.model}, viterbi)"

    def transcribe(self, audio: np.ndarray, sr: int, stem: str = "mix") -> Transcription:
        import numpy as np
        import scipy.signal
        import torch

        try:
            import torchcrepe
        except ImportError as e:  # pragma: no cover
            raise DependencyMissing("torchcrepe") from e
        mono = audio.mean(axis=0) if audio.ndim == 2 else audio
        y16 = scipy.signal.resample_poly(mono, 16000, sr).astype(np.float32) if sr != 16000 else mono
        t0 = time.monotonic()
        hop = 160  # 10 ms
        with torch.inference_mode():
            f0, per = torchcrepe.predict(torch.from_numpy(y16)[None], 16000, hop, self.fmin, self.fmax, self.model,
                                         decoder=torchcrepe.decode.viterbi, return_periodicity=True,
                                         batch_size=1024, device="cpu")  # fmt: skip
        per = torchcrepe.filter.median(per, 3)
        f0n, pn = f0[0].numpy(), per[0].numpy()
        times = np.arange(len(f0n)) * hop / 16000
        notes = f0_to_notes(times, f0n, pn, y16, 16000, voicing_threshold=self.voicing_threshold)
        return Transcription(
            self.name,
            self.version,
            "monophonic",
            stem,
            notes,
            round(time.monotonic() - t0, 2),
            {"fmin": self.fmin, "fmax": self.fmax, "voicing_threshold": self.voicing_threshold},
        )


class PyinTranscriber:
    """librosa pYIN (Mauch & Dixon 2014). No learned weights; baseline for the neural trackers."""

    name = "pyin"
    kind: Literal["polyphonic", "monophonic"] = "monophonic"

    def __init__(self, fmin: float = 50.0, fmax: float = 1500.0):
        self.fmin, self.fmax = fmin, fmax

    @property
    def version(self) -> str:
        return f"librosa {pkg_version('librosa')} pyin"

    def transcribe(self, audio: np.ndarray, sr: int, stem: str = "mix") -> Transcription:
        import librosa
        import numpy as np
        import scipy.signal

        mono = audio.mean(axis=0) if audio.ndim == 2 else audio
        y = scipy.signal.resample_poly(mono, 22050, sr).astype(np.float32) if sr != 22050 else mono
        t0 = time.monotonic()
        hop = 256
        f0, _, vp = librosa.pyin(y, fmin=self.fmin, fmax=self.fmax, sr=22050, frame_length=2048, hop_length=hop)
        times = librosa.times_like(f0, sr=22050, hop_length=hop)
        notes = f0_to_notes(times, np.nan_to_num(f0), np.nan_to_num(vp), y, 22050, voicing_threshold=0.5)
        return Transcription(self.name, self.version, "monophonic", stem, notes, round(time.monotonic() - t0, 2),
                             {"fmin": self.fmin, "fmax": self.fmax})  # fmt: skip
