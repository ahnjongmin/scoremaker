"""MIDI number <-> scientific pitch name (C4 = 60)."""

from __future__ import annotations

import re

_SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_RE = re.compile(r"^([A-Ga-g])([#b]{0,2})(-?\d)$")


def midi_to_name(midi: int) -> str:
    if not 0 <= midi <= 127:
        raise ValueError(f"midi out of range: {midi}")
    return f"{_SHARP_NAMES[midi % 12]}{midi // 12 - 1}"


def name_to_midi(name: str) -> int:
    m = _RE.match(name.strip())
    if not m:
        raise ValueError(f"invalid pitch name: {name!r}")
    step, acc, octave = m.group(1).upper(), m.group(2), int(m.group(3))
    alter = acc.count("#") - acc.count("b")
    midi = (octave + 1) * 12 + _STEP[step] + alter
    if not 0 <= midi <= 127:
        raise ValueError(f"pitch out of MIDI range: {name}")
    return midi
