"""Evaluation datasets → (audio path, GroundTruth) items.

Real recordings (fetched on demand, only the needed members of remote zips via HTTP range requests):
- MAESTRO v3 (piano, real Disklavier performances, note-aligned MIDI) — 30 s excerpts.
- TRIOS (Fritsch 2012; real chamber trios, per-instrument aligned MIDI) — 4 classical pieces + Take Five.
- GuitarSet (real acoustic guitar, JAMS note + chord annotations) — comping excerpts.
- vocadito (real solo singing, note annotations) — solo, and mixed over a synthetic backing (semi-synthetic).
Synthetic (rendered locally, exact ground truth): pop songs and Bach chorales (see synth.py).

Licences are research/NC; used privately for evaluation only (owner decision D-004).
"""

from __future__ import annotations

import csv
import io
import json
import random
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pretty_midi
import soundfile as sf

from .synth import GroundTruth, make_chorale, make_pop, render

MAESTRO_ZIP = "https://storage.googleapis.com/magentadata/datasets/maestro/v3.0.0/maestro-v3.0.0.zip"
TRIOS_ZIP = "https://zenodo.org/records/6797837/files/TRIOS%20Dataset.zip?download=1"
GUITARSET_ANN = "https://zenodo.org/records/3371780/files/annotation.zip?download=1"
GUITARSET_MIC = "https://zenodo.org/records/3371780/files/audio_mono-mic.zip?download=1"
VOCADITO_ZIP = "https://zenodo.org/records/5578807/files/vocadito.zip?download=1"


@dataclass
class Item:
    dataset: str
    audio: Path
    gt: GroundTruth
    real: bool


def _rz(url: str):  # type: ignore[no-untyped-def]
    from remotezip import RemoteZip

    return RemoteZip(url)


def _excerpt(src: Path, dst: Path, start: float, dur: float) -> float:
    info = sf.info(str(src))
    a = int(start * info.samplerate)
    y, sr = sf.read(str(src), start=a, frames=int(dur * info.samplerate), dtype="float32")
    sf.write(str(dst), y, sr)
    return len(y) / sr


def maestro(root: Path, n: int = 6, dur: float = 30.0, seed: int = 7) -> list[Item]:
    d = root / "maestro"
    d.mkdir(parents=True, exist_ok=True)
    items = []
    z = None
    meta = d / "maestro.csv"
    if not meta.exists():
        z = _rz(MAESTRO_ZIP)
        meta.write_bytes(z.read("maestro-v3.0.0/maestro-v3.0.0.csv"))
    rows = [r for r in csv.DictReader(meta.open()) if r["split"] == "test"]
    rng = random.Random(seed)
    for r in rng.sample(rows, n):
        stem = Path(r["audio_filename"]).stem
        wav, gtp = d / f"{stem}.wav", d / f"{stem}.json"
        if not gtp.exists():
            z = z or _rz(MAESTRO_ZIP)
            full = d / "_full.wav"
            full.write_bytes(z.read(f"maestro-v3.0.0/{r['audio_filename']}"))
            start = min(60.0, float(r["duration"]) / 3)
            got = _excerpt(full, wav, start, dur)
            full.unlink()
            pm = pretty_midi.PrettyMIDI(io.BytesIO(z.read(f"maestro-v3.0.0/{r['midi_filename']}")))
            notes = [(n.pitch, round(n.start - start, 4), round(min(n.end, start + got) - start, 4), n.velocity)
                     for i in pm.instruments for n in i.notes if start <= n.start < start + got]  # fmt: skip
            GroundTruth(name=stem, family="maestro", duration_s=got, tempo_bpm=0, key="", beats_per_bar=0, beats=[],
                        downbeats=[], chords=[], sections=[], tracks={"piano": notes},
                        meta={"composer": r["canonical_composer"], "title": r["canonical_title"],
                              "excerpt_start_s": start}).save(gtp)  # fmt: skip
        items.append(Item("maestro", wav, GroundTruth.load(gtp), True))
    return items


TRIOS_PIECES = {"brahms": ["horn", "piano", "violin"], "lussier": ["bassoon", "piano", "trumpet"],
                "mozart": ["clarinet", "piano", "viola"], "schubert": ["cello", "piano", "violin"]}  # fmt: skip


def trios(root: Path) -> list[Item]:
    d = root / "trios"
    d.mkdir(parents=True, exist_ok=True)
    items = []
    z = None
    for piece, insts in TRIOS_PIECES.items():
        wav, gtp = d / f"{piece}.wav", d / f"{piece}.json"
        if not gtp.exists():
            z = z or _rz(TRIOS_ZIP)
            wav.write_bytes(z.read(f"TRIOS Dataset/{piece}/mix.wav"))
            tracks = {}
            for inst in insts:
                pm = pretty_midi.PrettyMIDI(io.BytesIO(z.read(f"TRIOS Dataset/{piece}/{inst}.mid")))
                tracks[inst] = [(n.pitch, round(n.start, 4), round(n.end, 4), n.velocity)
                                for i in pm.instruments if not i.is_drum for n in i.notes]  # fmt: skip
            GroundTruth(name=piece, family="trios", duration_s=sf.info(str(wav)).duration, tempo_bpm=0, key="",
                        beats_per_bar=0, beats=[], downbeats=[], chords=[], sections=[], tracks=tracks,
                        meta={"instruments": insts}).save(gtp)  # fmt: skip
        items.append(Item("trios", wav, GroundTruth.load(gtp), True))
    return items


def guitarset(root: Path, n: int = 6, seed: int = 3) -> list[Item]:
    import jams

    d = root / "guitarset"
    d.mkdir(parents=True, exist_ok=True)
    za = _rz(GUITARSET_ANN) if not (d / "_index.json").exists() else None
    if za is not None:
        names = sorted(x for x in za.namelist() if x.endswith("_comp.jams"))
        (d / "_index.json").write_text(json.dumps(names))
    names = json.loads((d / "_index.json").read_text())
    rng = random.Random(seed)
    pick = rng.sample(names, n)
    items = []
    zm = None
    for jn in pick:
        stem = Path(jn).stem
        wav, gtp = d / f"{stem}.wav", d / f"{stem}.json"
        if not gtp.exists():
            za = za or _rz(GUITARSET_ANN)
            zm = zm or _rz(GUITARSET_MIC)
            wav.write_bytes(zm.read(f"{stem}_mic.wav"))
            jam = jams.load(io.StringIO(za.read(jn).decode()), validate=False)
            notes = []
            for ann in jam.search(namespace="note_midi"):
                for obs in ann.data:
                    notes.append((int(round(obs.value)), round(obs.time, 4), round(obs.time + obs.duration, 4), 80))
            chords = []
            # GuitarSet has two chord annotations: [0] = performed ("instructed") leadsheet, [1] = inferred
            ch = jam.search(namespace="chord")
            for obs in ch[0].data if ch else []:
                chords.append((round(obs.time, 4), round(obs.time + obs.duration, 4), str(obs.value)))
            tempo = jam.search(namespace="tempo")
            bpm = float(tempo[0].data[0].value) if tempo else 0.0
            key = jam.search(namespace="key_mode")
            key_s = str(key[0].data[0].value) if key else ""
            beats = [round(o.time, 4) for b in jam.search(namespace="beat_position")[:1] for o in b.data]
            downbeats = [round(o.time, 4) for b in jam.search(namespace="beat_position")[:1] for o in b.data
                         if o.value.get("position") == 1]  # fmt: skip
            GroundTruth(name=stem, family="guitarset", duration_s=sf.info(str(wav)).duration, tempo_bpm=bpm,
                        key=key_s.replace(":", " "), beats_per_bar=4, beats=beats, downbeats=downbeats, chords=chords,
                        sections=[], tracks={"guitar": notes}, meta={}).save(gtp)  # fmt: skip
        items.append(Item("guitarset", wav, GroundTruth.load(gtp), True))
    return items


def vocadito(root: Path, n: int = 10, seed: int = 5, with_backing: bool = True) -> list[Item]:
    d = root / "vocadito"
    d.mkdir(parents=True, exist_ok=True)
    z = None
    idx = d / "_index.json"
    if not idx.exists():
        z = _rz(VOCADITO_ZIP)
        idx.write_text(json.dumps(sorted(z.namelist())))
    names = [x for x in json.loads(idx.read_text()) if "__MACOSX" not in x and "/._" not in x]
    audios = sorted(x for x in names if x.endswith(".wav") and x.startswith("Audio/"))
    rng = random.Random(seed)
    items = []
    for a in rng.sample(audios, min(n, len(audios))):
        stem = Path(a).stem  # vocadito_N
        wav, gtp = d / f"{stem}.wav", d / f"{stem}.json"
        if not gtp.exists():
            z = z or _rz(VOCADITO_ZIP)
            wav.write_bytes(z.read(a))
            ann = [x for x in names if f"/{stem}_notesA1.csv" in x]
            rows = list(csv.reader(io.StringIO(z.read(ann[0]).decode())))
            notes = []
            for r in rows:
                if len(r) >= 3:
                    on, hz, dur = float(r[0]), float(r[1]), float(r[2])
                    notes.append((int(round(69 + 12 * np.log2(hz / 440.0))), round(on, 4), round(on + dur, 4), 80))
            GroundTruth(name=stem, family="vocadito", duration_s=sf.info(str(wav)).duration, tempo_bpm=0, key="",
                        beats_per_bar=0, beats=[], downbeats=[], chords=[], sections=[],
                        tracks={"melody": notes}, meta={"annotator": "A1"}).save(gtp)  # fmt: skip
        gt = GroundTruth.load(gtp)
        items.append(Item("vocadito_solo", wav, gt, True))
        if with_backing:
            items.append(_with_backing(d, wav, gt, seed=zlib.crc32(stem.encode()) % 1000))
    return items


def _with_backing(d: Path, voice_wav: Path, gt: GroundTruth, seed: int) -> Item:
    """Real voice + synthetic backing at about −3 dB vocal-to-backing ratio (semi-synthetic)."""
    out = d / f"{voice_wav.stem}_mix.wav"
    gtp = d / f"{voice_wav.stem}_mix.json"
    if not gtp.exists():
        bk = make_pop(seed, d, melody_program=None)
        backing, bsr = sf.read(str(d / f"{bk.name}.wav"), dtype="float32")
        voice, vsr = sf.read(str(voice_wav), dtype="float32")
        if voice.ndim == 2:
            voice = voice.mean(axis=1)
        import scipy.signal

        if vsr != bsr:
            voice = scipy.signal.resample_poly(voice, bsr, vsr).astype(np.float32)
        # drop the backing's own melody track: re-render without it
        pm = pretty_midi.PrettyMIDI(str(d / f"{bk.name}.mid"))
        pm.instruments = [i for i in pm.instruments if i.name != "melody"]
        render(pm, d / f"{bk.name}-nomel.wav")
        backing, _ = sf.read(str(d / f"{bk.name}-nomel.wav"), dtype="float32")
        backing = backing.mean(axis=1) if backing.ndim == 2 else backing
        n = len(voice)
        backing = np.resize(backing, n)
        rv, rb = np.sqrt(np.mean(voice**2)), np.sqrt(np.mean(backing**2)) + 1e-9
        mix = voice + backing * (rv / rb) * 10 ** (3 / 20)
        mix = mix / (np.abs(mix).max() + 1e-9) * 0.9
        sf.write(str(out), mix, bsr)
        g2 = GroundTruth(**{**gt.__dict__, "name": out.stem, "family": "vocadito_mix",
                            "meta": {"backing": bk.name, "vocal_to_backing_db": -3}})  # fmt: skip
        g2.save(gtp)
    return Item("vocadito_mix", out, GroundTruth.load(gtp), False)


def synthetic(root: Path, n_pop: int = 8, chorales: tuple[str, ...] = ("bwv66.6", "bwv269", "bwv347", "bwv153.1"),
              ) -> list[Item]:  # fmt: skip
    d = root / "synthetic"
    d.mkdir(parents=True, exist_ok=True)
    items = []
    voice_like = [52, 53, 54, 53, 65, 73, 81, 52]
    for i in range(n_pop):
        name = f"pop-{100 + i:03d}"
        if not (d / f"{name}.json").exists():
            make_pop(100 + i, d, melody_program=voice_like[i % len(voice_like)])
        items.append(Item("synth_pop", d / f"{name}.wav", GroundTruth.load(d / f"{name}.json"), False))
    for k, bwv in enumerate(chorales):
        ens = "strings" if k % 2 == 0 else "mixed"
        name = f"chorale-{bwv.replace('.', '_')}-{ens}"
        if not (d / f"{name}.json").exists():
            make_chorale(bwv, d, ens)
        items.append(Item("synth_chorale", d / f"{name}.wav", GroundTruth.load(d / f"{name}.json"), False))
    return items
