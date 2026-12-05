"""Synthetic evaluation songs with exact ground truth, rendered with FluidSynth (FluidR3_GM).

Two families:
- ``pop``: verse/chorus songs (melody on a voice-like or lead patch, bass, keyboard/guitar comping, drums)
  generated from a seed. Ground truth: notes per track, chords, key, tempo, beats, downbeats, sections.
- ``chorale``: J.S. Bach chorales from the music21 corpus played by a string or mixed quartet.

Limits (stated in the report): GM samples are cleaner and more regular than real recordings; the "vocal" is a
sampled choir/lead patch, not a human voice. Scores on this set are an upper bound for real audio.
"""

from __future__ import annotations

import json
import random
import subprocess  # noqa: S404
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pretty_midi

SF2 = "/usr/share/sounds/sf2/FluidR3_GM.sf2"
PC = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]
# progressions as (scale degree index, quality)
PROGRESSIONS_MAJOR = [
    [(0, "maj"), (4, "maj"), (5, "min"), (3, "maj")],  # I V vi IV
    [(5, "min"), (3, "maj"), (0, "maj"), (4, "maj")],  # vi IV I V
    [(0, "maj"), (5, "min"), (3, "maj"), (4, "maj")],  # I vi IV V
    [(3, "maj"), (4, "maj"), (2, "min"), (5, "min")],  # IV V iii vi
    [(0, "maj"), (3, "maj"), (4, "7"), (0, "maj")],  # I IV V7 I
    [(1, "min7"), (4, "7"), (0, "maj7"), (0, "maj7")],  # ii7 V7 Imaj7
]
PROGRESSIONS_MINOR = [
    [(0, "min"), (5, "maj"), (2, "maj"), (6, "maj")],  # i VI III VII
    [(0, "min"), (3, "min"), (4, "7"), (0, "min")],  # i iv V7 i
    [(0, "min"), (6, "maj"), (5, "maj"), (4, "maj")],  # i VII VI V
]
QUAL = {"maj": [0, 4, 7], "min": [0, 3, 7], "7": [0, 4, 7, 10], "maj7": [0, 4, 7, 11], "min7": [0, 3, 7, 10]}


@dataclass
class GroundTruth:
    name: str
    family: str
    duration_s: float
    tempo_bpm: float
    key: str  # "C major"
    beats_per_bar: int
    beats: list[float]
    downbeats: list[float]
    chords: list[tuple[float, float, str]]  # (start, end, Harte label)
    sections: list[tuple[float, float, str]]
    tracks: dict[str, list[tuple[int, float, float, int]]]  # role -> (pitch, on, off, vel)
    meta: dict[str, Any] = field(default_factory=dict)

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.__dict__, indent=1), encoding="utf-8")

    @staticmethod
    def load(path: Path) -> GroundTruth:
        return GroundTruth(**json.loads(path.read_text(encoding="utf-8")))


def render(pm: pretty_midi.PrettyMIDI, out_wav: Path, sr: int = 44100, gain: float = 0.6) -> Path:
    mid = out_wav.with_suffix(".mid")
    pm.write(str(mid))
    subprocess.run(["fluidsynth", "-ni", "-q", "-g", str(gain), "-r", str(sr), "-F", str(out_wav), SF2, str(mid)],  # noqa: S603, S607
                   check=True, capture_output=True, timeout=600)  # fmt: skip
    return out_wav


def make_pop(seed: int, out_dir: Path, *, minor: bool | None = None, tempo: float | None = None,
             melody_program: int | None = None, comp: str | None = None) -> GroundTruth:  # fmt: skip
    rng = random.Random(seed)
    minor = rng.random() < 0.3 if minor is None else minor
    tonic = rng.randrange(12)
    tempo = tempo or rng.choice([76, 84, 92, 100, 108, 116, 124, 132])
    spb = 60.0 / tempo
    scale = MINOR_SCALE if minor else MAJOR_SCALE
    progs = PROGRESSIONS_MINOR if minor else PROGRESSIONS_MAJOR
    verse_prog, chorus_prog = rng.sample(progs, 2)
    melody_program = melody_program if melody_program is not None else rng.choice([52, 53, 54, 65, 73, 81])
    comp = comp or rng.choice(["piano", "guitar", "epiano"])
    comp_program = {"piano": 0, "guitar": 25, "epiano": 4}[comp]

    pm = pretty_midi.PrettyMIDI(initial_tempo=tempo)
    mel = pretty_midi.Instrument(program=melody_program, name="melody")
    bass = pretty_midi.Instrument(program=rng.choice([33, 34, 38]), name="bass")
    keys = pretty_midi.Instrument(program=comp_program, name="comp")
    drums = pretty_midi.Instrument(program=0, is_drum=True, name="drums")

    # form: intro(4) verse(8) chorus(8) verse(8) chorus(8) outro(4) bars
    form = [("intro", 4, verse_prog), ("verse", 8, verse_prog), ("chorus", 8, chorus_prog),
            ("verse", 8, verse_prog), ("chorus", 8, chorus_prog), ("outro", 4, chorus_prog)]  # fmt: skip
    t = 0.0
    chords: list[tuple[float, float, str]] = []
    sections: list[tuple[float, float, str]] = []
    beats, downbeats = [], []
    prev_mel = 60 + tonic + 12 * (tonic > 6) * -1
    motif_cache: dict[str, list[tuple[float, float, int]]] = {}
    for sec, bars, prog in form:
        s0 = t
        for b in range(bars):
            deg, q = prog[b % len(prog)]
            root_pc = (tonic + scale[deg]) % 12
            tones = [(root_pc + iv) % 12 for iv in QUAL[q]]
            bar_start = t
            downbeats.append(round(bar_start, 4))
            for k in range(4):
                beats.append(round(bar_start + k * spb, 4))
            chords.append((round(bar_start, 4), round(bar_start + 4 * spb, 4), f"{PC[root_pc]}:{q}"))
            # bass: root on 1, root/fifth on 3, approach note on 4& in chorus
            broot = 36 + root_pc if root_pc >= 4 else 48 + root_pc - 12 + 12 * (root_pc < 4)
            pattern = [(0, 1.5, broot), (1.5, 0.5, broot), (2, 1.5, broot + (7 if rng.random() < 0.5 else 0)),
                       (3.5, 0.5, broot)]  # fmt: skip
            if sec == "intro":
                pattern = [(0, 3.9, broot)]
            for off, d, p in pattern:
                bass.notes.append(pretty_midi.Note(88, p, bar_start + off * spb, bar_start + (off + d) * spb - 0.02))
            # comp
            voicing = sorted(60 + ((pc - 60) % 12) for pc in tones)
            voicing = [v if v < 72 else v - 12 for v in voicing]
            if comp == "guitar":
                for k in range(8):
                    vel = 72 if k % 2 == 0 else 56
                    for p in voicing:
                        keys.notes.append(pretty_midi.Note(vel, p, bar_start + k * spb / 2,
                                                           bar_start + (k + 1) * spb / 2 - 0.03))  # fmt: skip
            else:
                hits = [(0, 1.0), (1.5, 0.5), (2, 1.0), (3, 1.0)] if sec in ("chorus", "outro") else [(0, 2), (2, 2)]
                for off, d in hits:
                    for p in voicing:
                        keys.notes.append(
                            pretty_midi.Note(64, p, bar_start + off * spb, bar_start + (off + d) * spb - 0.04)
                        )
            # drums (no drums in intro bars 1-2)
            if not (sec == "intro" and b < 2):
                for k in range(8):
                    tt = bar_start + k * spb / 2
                    drums.notes.append(pretty_midi.Note(60 + (k % 2) * 10, 42, tt, tt + 0.05))
                for k in (0, 2.5) if sec == "chorus" else (0, 2):
                    drums.notes.append(pretty_midi.Note(100, 36, bar_start + k * spb, bar_start + k * spb + 0.1))
                for k in (1, 3):
                    drums.notes.append(pretty_midi.Note(95, 38, bar_start + k * spb, bar_start + k * spb + 0.1))
            # melody (not in intro/outro): motif per (section, bar%4) repeated for structure
            if sec in ("verse", "chorus"):
                key_m = f"{sec}{b % 4}"
                if key_m not in motif_cache:
                    rhythm = rng.choice([[1, 1, 1, 1], [1.5, 0.5, 1, 1], [0.5, 0.5, 1, 2], [1, 0.5, 0.5, 2],
                                         [2, 1, 1], [0.5, 0.5, 0.5, 0.5, 2]])  # fmt: skip
                    notes, pos = [], 0.0
                    for i, d in enumerate(rhythm):
                        if i == 0 or rng.random() < 0.55:
                            cands = [p for p in range(prev_mel - 7, prev_mel + 8) if p % 12 in tones]
                        else:
                            cands = [p for p in range(prev_mel - 3, prev_mel + 4)
                                     if (p - tonic) % 12 in scale]  # fmt: skip
                        cands = [p for p in cands if 62 <= p <= 79] or [prev_mel]
                        p = min(cands, key=lambda c: abs(c - prev_mel) + rng.random() * 4)
                        notes.append((pos, d, p + (12 if sec == "chorus" and p < 67 else 0)))
                        prev_mel = p
                        pos += d
                    motif_cache[key_m] = notes
                for off, d, p in motif_cache[key_m]:
                    mel.notes.append(pretty_midi.Note(96, p, bar_start + off * spb, bar_start + (off + d) * spb - 0.03))
            t = bar_start + 4 * spb
        sections.append((round(s0, 4), round(t, 4), sec))
    for inst in (mel, bass, keys, drums):
        pm.instruments.append(inst)
    name = f"pop-{seed:03d}"
    wav = render(pm, out_dir / f"{name}.wav")
    tracks = {}
    for role, inst in (("melody", mel), ("bass", bass), ("comp", keys)):
        tracks[role] = [(n.pitch, round(n.start, 4), round(n.end, 4), n.velocity) for n in inst.notes]
    gt = GroundTruth(name=name, family="pop", duration_s=round(t, 3), tempo_bpm=tempo,
                     key=f"{PC[tonic]} {'minor' if minor else 'major'}", beats_per_bar=4, beats=beats,
                     downbeats=downbeats, chords=chords, sections=sections, tracks=tracks,
                     meta={"melody_program": melody_program, "comp": comp, "audio": wav.name})  # fmt: skip
    gt.save(out_dir / f"{name}.json")
    return gt


QUARTETS = {
    "strings": [40, 40, 41, 42],  # violin, violin, viola, cello (our target instruments)
    "mixed": [73, 40, 41, 42],  # flute, violin, viola, cello
}


def make_chorale(bwv: str, out_dir: Path, ensemble: str = "strings", tempo: float = 72) -> GroundTruth:
    from music21 import corpus

    score = corpus.parse(f"bach/{bwv}")
    ks = score.analyze("key")
    pm = pretty_midi.PrettyMIDI(initial_tempo=tempo)
    spq = 60.0 / tempo
    tracks: dict[str, list[tuple[int, float, float, int]]] = {}
    roles = ["soprano", "alto", "tenor", "bass"]
    total_q = 0.0
    for i, part in enumerate(score.parts[:4]):
        inst = pretty_midi.Instrument(program=QUARTETS[ensemble][i], name=roles[i])
        notes = []
        for n in part.flatten().notes:
            if n.isChord:
                continue
            on = float(n.offset) * spq
            off = (float(n.offset) + float(n.quarterLength)) * spq - 0.02
            total_q = max(total_q, float(n.offset + n.quarterLength))
            inst.notes.append(pretty_midi.Note(80, n.pitch.midi, on, off))
            notes.append((n.pitch.midi, round(on, 4), round(off, 4), 80))
        tracks[roles[i]] = notes
        pm.instruments.append(inst)
    name = f"chorale-{bwv.replace('.', '_')}-{ensemble}"
    wav = render(pm, out_dir / f"{name}.wav", gain=0.8)
    ts = score.recurse().getElementsByClass("TimeSignature")
    num = ts[0].numerator if ts else 4
    beats = [round(k * spq, 4) for k in range(int(total_q))]
    pickup = float(score.parts[0].getElementsByClass("Measure")[0].duration.quarterLength)
    pickup = pickup if pickup < num else 0.0
    downbeats = [round((pickup + k * num) * spq, 4) for k in range(int((total_q - pickup) // num) + 1)]
    mode = "minor" if ks.mode == "minor" else "major"
    tonic = PC[ks.tonic.pitchClass]
    gt = GroundTruth(
        name=name,
        family="chorale",
        duration_s=round(total_q * spq, 3),
        tempo_bpm=tempo,
        key=f"{tonic} {mode}",
        beats_per_bar=num,
        beats=beats,
        downbeats=downbeats,
        chords=[],
        sections=[],
        tracks=tracks,
        meta={"bwv": bwv, "ensemble": ensemble, "audio": wav.name},
    )
    gt.save(out_dir / f"{name}.json")
    return gt
