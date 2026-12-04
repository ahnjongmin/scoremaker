"""Score -> Standard MIDI File (type 1). Phase 1 placeholder exporter."""

from __future__ import annotations

import io

import mido

from orchestrator_core.mock_score import Score

TPB = 480


def _channel(i: int) -> int:
    ch = i % 15
    return ch + 1 if ch >= 9 else ch  # skip channel index 9 (GM percussion)


def score_to_midi(score: Score) -> bytes:
    mf = mido.MidiFile(type=1, ticks_per_beat=TPB, charset="utf-8")
    meta = mido.MidiTrack()
    meta.append(mido.MetaMessage("track_name", name=score.title[:120], time=0))
    meta.append(mido.MetaMessage("text", text=score.subtitle[:200], time=0))
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(score.tempo_bpm), time=0))
    meta.append(mido.MetaMessage("time_signature", numerator=score.beats, denominator=score.beat_type, time=0))
    meta.append(mido.MetaMessage("key_signature", key="C", time=0))
    mf.tracks.append(meta)
    ticks_per_div = TPB // score.divisions
    for i, part in enumerate(score.parts):
        ch = _channel(i)
        tr = mido.MidiTrack()
        tr.append(mido.MetaMessage("track_name", name=part.name, time=0))
        tr.append(mido.Message("program_change", program=part.midi_program - 1, channel=ch, time=0))
        events: list[tuple[int, int, str, int]] = []  # (tick, order, type, note)
        for staff in part.staves:
            t = 0
            for measure in staff.measures:
                for ev in measure:
                    for p in ev.pitches:
                        events.append((t, 1, "note_on", p))
                        events.append((t + ev.dur * ticks_per_div, 0, "note_off", p))
                    t += ev.dur * ticks_per_div
        events.sort()
        last = 0
        for tick, _, typ, note in events:
            tr.append(
                mido.Message(typ, note=note, velocity=80 if typ == "note_on" else 0, channel=ch, time=tick - last)
            )
            last = tick
        mf.tracks.append(tr)
    buf = io.BytesIO()
    mf.save(file=buf)
    return buf.getvalue()
