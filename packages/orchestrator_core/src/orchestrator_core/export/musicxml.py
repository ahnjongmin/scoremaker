"""Minimal MusicXML 4.0 partwise writer for the Phase 1 placeholder score.

Phase 7 replaces this with the full IR -> MusicXML writer.
"""

from __future__ import annotations

from xml.sax.saxutils import escape

from orchestrator_core.mock_score import Event, Score

_STEPS = [
    ("C", 0),
    ("C", 1),
    ("D", 0),
    ("D", 1),
    ("E", 0),
    ("F", 0),
    ("F", 1),
    ("G", 0),
    ("G", 1),
    ("A", 0),
    ("A", 1),
    ("B", 0),
]
_CLEF = {"treble": ("G", 2), "bass": ("F", 4), "alto": ("C", 3), "tenor": ("C", 4)}


def _type_for(dur: int, divisions: int) -> tuple[str, bool]:
    q = dur / divisions
    table = {
        4: ("whole", False),
        3: ("half", True),
        2: ("half", False),
        1.5: ("quarter", True),
        1: ("quarter", False),
        0.75: ("eighth", True),
        0.5: ("eighth", False),
        0.25: ("16th", False),
    }
    if q not in table:
        raise ValueError(f"unsupported duration {dur} divisions")
    return table[q]


def _note_xml(ev: Event, divisions: int, voice: int, staff: int | None) -> list[str]:
    typ, dot = _type_for(ev.dur, divisions)
    tail = f"<voice>{voice}</voice><type>{typ}</type>" + ("<dot/>" if dot else "")
    if staff is not None:
        tail += f"<staff>{staff}</staff>"
    if not ev.pitches:
        return [f"<note><rest/><duration>{ev.dur}</duration>{tail}</note>"]
    out = []
    for i, midi in enumerate(sorted(ev.pitches)):
        step, alter = _STEPS[midi % 12]
        octave = midi // 12 - 1
        alter_xml = f"<alter>{alter}</alter>" if alter else ""
        chord = "<chord/>" if i else ""
        out.append(
            f"<note>{chord}<pitch><step>{step}</step>{alter_xml}<octave>{octave}</octave></pitch>"
            f"<duration>{ev.dur}</duration>{tail}</note>"
        )
    return out


def score_to_musicxml(score: Score) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" '
        '"http://www.musicxml.org/dtds/partwise.dtd">',
        '<score-partwise version="4.0">',
        f"<work><work-title>{escape(score.title)}</work-title></work>",
        "<identification><encoding><software>scoremaker orchestrator-core</software></encoding>"
        f'<miscellaneous><miscellaneous-field name="notice">{escape(score.subtitle)}</miscellaneous-field>'
        "</miscellaneous></identification>",
        f'<credit page="1"><credit-type>title</credit-type><credit-words justify="center" valign="top" '
        f'font-size="20">{escape(score.title)}</credit-words></credit>',
        f'<credit page="1"><credit-type>subtitle</credit-type><credit-words justify="center" valign="top" '
        f'font-size="10">{escape(score.subtitle)}</credit-words></credit>',
        "<part-list>",
    ]
    for i, part in enumerate(score.parts):
        lines.append(
            f'<score-part id="{part.id}"><part-name>{escape(part.name)}</part-name>'
            f"<part-abbreviation>{escape(part.abbrev)}</part-abbreviation>"
            f'<midi-instrument id="{part.id}-I1"><midi-channel>{_channel(i)}</midi-channel>'
            f"<midi-program>{part.midi_program}</midi-program></midi-instrument></score-part>"
        )
    lines.append("</part-list>")
    n_measures = len(score.parts[0].staves[0].measures) if score.parts else 0
    bar = score.divisions * score.beats * 4 // score.beat_type
    for part in score.parts:
        lines.append(f'<part id="{part.id}">')
        multi = len(part.staves) > 1
        for m in range(n_measures):
            lines.append(f'<measure number="{m + 1}">')
            if m == 0:
                clefs = "".join(
                    f'<clef number="{si + 1}"><sign>{_CLEF[s.clef][0]}</sign><line>{_CLEF[s.clef][1]}</line></clef>'
                    if multi
                    else f"<clef><sign>{_CLEF[s.clef][0]}</sign><line>{_CLEF[s.clef][1]}</line></clef>"
                    for si, s in enumerate(part.staves)
                )
                staves = f"<staves>{len(part.staves)}</staves>" if multi else ""
                lines.append(
                    f"<attributes><divisions>{score.divisions}</divisions><key><fifths>{score.key_fifths}"
                    f"</fifths></key><time><beats>{score.beats}</beats><beat-type>{score.beat_type}</beat-type>"
                    f"</time>{staves}{clefs}</attributes>"
                )
                if part is score.parts[0]:
                    lines.append(
                        '<direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit>'
                        f"<per-minute>{score.tempo_bpm}</per-minute></metronome></direction-type>"
                        f'<sound tempo="{score.tempo_bpm}"/></direction>'
                    )
            for si, staff in enumerate(part.staves):
                if si > 0:
                    lines.append(f"<backup><duration>{bar}</duration></backup>")
                events = staff.measures[m]
                if sum(e.dur for e in events) != bar:
                    raise ValueError(f"measure {m + 1} of {part.name} has wrong length")
                for ev in events:
                    lines.extend(_note_xml(ev, score.divisions, voice=si + 1, staff=si + 1 if multi else None))
            if m == n_measures - 1:
                lines.append('<barline location="right"><bar-style>light-heavy</bar-style></barline>')
            lines.append("</measure>")
        lines.append("</part>")
    lines.append("</score-partwise>")
    return "\n".join(lines) + "\n"


def _channel(i: int) -> int:
    ch = i % 15 + 1
    return ch + 1 if ch >= 10 else ch  # skip percussion channel 10
