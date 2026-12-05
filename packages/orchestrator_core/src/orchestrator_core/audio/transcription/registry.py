from __future__ import annotations

from typing import Any

from .base import Transcriber


def get_transcriber(name: str, **kw: Any) -> Transcriber:
    if name == "basic_pitch":
        from .basic_pitch_adapter import BasicPitchTranscriber

        return BasicPitchTranscriber(**kw)
    if name == "piano_transcription":
        from .piano_adapter import PianoTranscriber

        return PianoTranscriber(**kw)
    if name == "crepe":
        from .monophonic import CrepeTranscriber

        return CrepeTranscriber(**kw)
    if name == "pyin":
        from .monophonic import PyinTranscriber

        return PyinTranscriber(**kw)
    raise KeyError(f"Unknown transcriber: {name}")


def available_transcribers() -> list[str]:
    return ["basic_pitch", "piano_transcription", "crepe", "pyin"]
