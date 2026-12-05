"""Deterministic synthetic analysis IR for tests (TEST DATA — not derived from audio).

A 16-bar song in G major at 96 bpm: I–vi–IV–V7 progression, a stepwise vocal-range melody, a root/fifth bass and
block-chord comp, with intro/verse/chorus/outro sections and melody/bass/harmony layers like Phase 2 produces.
"""

from __future__ import annotations

from orchestrator_core.ir import models as ir

PROG = [(7, "maj", [55, 59, 62]), (4, "min", [52, 55, 59]), (0, "maj", [48, 52, 55]), (2, "7", [50, 54, 57, 60])]
MELODY = [  # (beat offset in the 4-bar phrase, beats, midi)
    (0, 1, 67),
    (1, 1, 69),
    (2, 1, 71),
    (3, 1, 74),
    (4, 2, 76),
    (6, 1, 74),
    (7, 1, 71),
    (8, 1, 72),
    (9, 1, 71),
    (10, 1, 69),
    (11, 1, 67),
    (12, 1.5, 66),
    (13.5, 0.5, 67),
    (14, 2, 69),
]


def demo_song_ir(bpm: float = 96.0, bars: int = 16) -> ir.IRDocument:
    beat = 60.0 / bpm
    algo = ir.Source(kind="algorithm", adapter="test.fixture", adapter_version="1", execution_mode="production")
    mel_src = ir.Source(kind="model", adapter="test.fixture", stem="vocals")
    mix_src = ir.Source(kind="model", adapter="test.fixture", stem="mix")
    names = {7: "G", 4: "E", 0: "C", 2: "D"}
    chords, mel, bass, harm = [], [], [], []
    for bar in range(bars):
        root, q, tones = PROG[bar % 4]
        t0 = bar * 4 * beat
        chords.append(
            ir.ChordEvent(
                time_s=t0,
                end_s=t0 + 4 * beat,
                root=names[root],
                quality=q,
                label=f"{names[root]}:{q}",
                confidence=0.9,
                source=algo,
            )
        )
        for k in (0, 2):
            p = 43 + (root - 7) % 12 if k == 0 else 43 + (root - 7) % 12 + 7
            bass.append(
                ir.Note(
                    pitch=ir.Pitch(midi=p),
                    start_s=round(t0 + k * beat, 4),
                    duration_s=round(1.9 * beat, 4),
                    role="bass",
                    confidence=0.8,
                    source=mix_src,
                )
            )
            for tp in tones:
                harm.append(
                    ir.Note(
                        pitch=ir.Pitch(midi=tp + 12),
                        start_s=round(t0 + k * beat, 4),
                        duration_s=round(1.9 * beat, 4),
                        role="harmony",
                        confidence=0.7,
                        source=mix_src,
                    )
                )
    # melody in bars 5-8 and 9-12 (verse, chorus an octave higher), intro/outro without melody
    for phrase, shift in ((1, 0), (2, 12)):
        base = phrase * 16 * beat
        for off, dur, p in MELODY:
            mel.append(
                ir.Note(
                    pitch=ir.Pitch(midi=p + shift - 12 * (shift > 0 and p + shift > 86)),
                    start_s=round(base + off * beat, 4),
                    duration_s=round(dur * beat * 0.95, 4),
                    role="melody",
                    confidence=0.85,
                    source=mel_src,
                )
            )
    mel.sort(key=lambda n: n.start_s)
    bass.sort(key=lambda n: n.start_s)
    harm.sort(key=lambda n: (n.start_s, n.pitch.midi))
    parts = [
        ir.Part(name="Melody (vocals)", source_stem="vocals", voices=[ir.Voice(number=1, role="melody", events=mel)]),
        ir.Part(name="Bass (mix)", source_stem="mix", voices=[ir.Voice(number=1, role="bass", events=bass)]),
        ir.Part(name="Harmony (mix)", source_stem="mix", voices=[ir.Voice(number=1, role="harmony", events=harm)]),
    ]
    layers = [
        ir.MusicalLayer(kind=k, part_id=p.id, note_ids=[n.id for n in p.voices[0].events], confidence=0.8, source=algo)
        for k, p in zip(("melody", "bass", "harmony"), parts, strict=True)
    ]
    n_beats = bars * 4
    sec = [("intro", 0, 4), ("verse", 4, 8), ("chorus", 8, 12), ("outro", 12, 16)]
    glob = ir.GlobalInfo(
        duration_s=round(n_beats * beat, 4),
        tempo_map=[ir.TempoEvent(time_s=0.0, bpm=bpm, confidence=0.9, source=algo)],
        beat_grid=[
            ir.Beat(time_s=round(i * beat, 4), is_downbeat=i % 4 == 0, beat_in_bar=i % 4 + 1, confidence=0.9)
            for i in range(n_beats)
        ],
        time_signatures=[ir.TimeSignatureEvent(time_s=0.0, numerator=4, denominator=4, confidence=0.9, source=algo)],
        key_map=[ir.KeyEvent(time_s=0.0, tonic="G", mode="major", fifths=1, confidence=0.9, source=algo)],
        measures=[
            ir.Measure(index=m, number=str(m + 1), start_s=m * 4 * beat, end_s=(m + 1) * 4 * beat) for m in range(bars)
        ],
        sections=[
            ir.Section(
                label=lab,
                function=lab,
                start_measure=a,
                end_measure=b - 1,
                start_s=a * 4 * beat,
                end_s=b * 4 * beat,
                confidence=0.8,
                source=algo,
            )
            for lab, a, b in sec
        ],
        chords=chords,
    )
    return ir.IRDocument(
        provenance=ir.Provenance(
            pipeline_version="test-fixture",
            input_sha256="0" * 64,
            input_kind="audio",
            input_class="vocal_with_accomp",
            execution_mode="production",
        ),
        global_=glob,
        parts=parts,
        layers=layers,
        diagnostics={"test_fixture": True},
    )
