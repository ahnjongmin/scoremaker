"""Musical IR v1 — analysis stage subset.

Analysis stage (Phase 2): provenance, source links (original asset + stems), tempo map, beat grid, time
signatures, key map, measures (from downbeats), sections, chords, parts/voices/notes (performance time), layers,
per-item confidence and source.
Arranged stage (Phase 3): quantised ``pos``/``duration`` (beats, rational), ``Part.instrument_id``, per-note
``origin`` (arrangement provenance) and ``arrangement`` metadata. Rests/ties are implicit (gaps / exporter).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION: Final = "1.0.0"

Confidence = Annotated[float, Field(ge=0.0, le=1.0)]
Rational = tuple[int, int]
StemKind = Literal["mix", "vocals", "drums", "bass", "other", "piano", "guitar"]
ExecMode = Literal["production", "mock", "fallback"]


def new_id() -> str:
    return uuid.uuid4().hex


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(_M):
    kind: Literal["model", "algorithm", "user", "symbolic_import", "arranger", "mock"]
    adapter: str | None = None
    adapter_version: str | None = None
    stem: StemKind | None = None
    execution_mode: ExecMode = "production"


class AdapterRun(_M):
    name: str
    version: str
    execution_mode: ExecMode
    step: str
    duration_ms: int | None = None
    degraded: bool = False
    fallback_from: str | None = None
    error: str | None = None


class SourceAudio(_M):
    """Link from the IR back to the exact audio it was computed from."""

    role: Literal["original", "normalized", "stem"]
    stem: StemKind | None = None
    sha256: str | None = None
    asset_id: str | None = None  # SourceAsset id (original)
    artifact_key: str | None = None  # artifact filename for stems (resolved to an Artifact by the API)
    sample_rate: int | None = None
    channels: int | None = None
    duration_s: float | None = None
    gain_db: float | None = None  # gain applied relative to the original
    quality: dict[str, float] | None = None


class Provenance(_M):
    pipeline_version: str
    input_sha256: str
    input_kind: Literal["audio", "midi", "musicxml"]
    input_class: Literal["solo_piano", "monophonic", "vocal_with_accomp", "small_ensemble", "large_ensemble",
                         "instrumental_with_accomp", "unknown"] | None = None  # fmt: skip
    adapters: list[AdapterRun] = []
    execution_mode: Literal["production", "mock", "mixed"]
    sources: list[SourceAudio] = []
    seed: int | None = None
    settings_hash: str | None = None


class TempoEvent(_M):
    time_s: float
    pos: Rational | None = None
    bpm: float
    curve: Literal["step", "linear"] = "step"
    confidence: Confidence
    source: Source


class Beat(_M):
    time_s: float
    is_downbeat: bool
    beat_in_bar: int | None = None
    confidence: Confidence


class TimeSignatureEvent(_M):
    measure_index: int | None = None
    time_s: float
    numerator: int
    denominator: int
    confidence: Confidence
    source: Source


class KeyEvent(_M):
    time_s: float
    pos: Rational | None = None
    tonic: str
    mode: Literal["major", "minor", "dorian", "mixolydian", "other"]
    fifths: int = Field(ge=-7, le=7)
    confidence: Confidence
    source: Source
    alternatives: list[tuple[str, float]] = []


class Measure(_M):
    index: int
    number: str
    start_pos: Rational | None = None
    length: Rational | None = None
    start_s: float
    end_s: float
    is_pickup: bool = False


class Section(_M):
    id: str = Field(default_factory=new_id)
    label: str
    function: Literal["intro", "verse", "prechorus", "chorus", "bridge", "interlude", "outro", "A", "B", "C",
                      "other"]  # fmt: skip
    function_confidence: Confidence = 0.0
    start_measure: int | None = None
    end_measure: int | None = None
    start_s: float
    end_s: float
    similarity_group: str | None = None
    confidence: Confidence
    source: Source


class ChordEvent(_M):
    id: str = Field(default_factory=new_id)
    time_s: float
    end_s: float
    pos: Rational | None = None
    duration: Rational | None = None
    root: str | None
    quality: str
    bass: str | None = None
    extensions: list[str] = []
    roman: str | None = None
    function: Literal["T", "S", "D", "other"] | None = None
    label: str
    confidence: Confidence
    source: Source
    alternatives: list[tuple[str, float]] = []


class Pitch(_M):
    midi: int = Field(ge=0, le=127)
    step: Literal["C", "D", "E", "F", "G", "A", "B"] | None = None
    alter: int | None = None
    octave: int | None = None
    cents: float = 0.0


class ConfidenceDetail(_M):
    model_prob: float | None = None
    separation_quality: float | None = None
    agreement: float | None = None
    harmonic_fit: float | None = None
    duration_stability: float | None = None
    calibrated: bool = False


class NoteOrigin(_M):
    """How an arranged note came about (docs/MUSICAL_IR_SCHEMA.md §4)."""

    source_note_ids: list[str] = []
    operation: Literal["copy", "octave_shift", "split", "merge", "revoice", "generated_texture",
                       "generated_counterline", "simplified", "transposed", "auto_fix"]  # fmt: skip
    octave_shift: int = 0
    generator: str | None = None
    plan_ref: str | None = None
    layer: str | None = None  # melody | bass | harmony | counter | texture


class Note(_M):
    type: Literal["note"] = "note"
    id: str = Field(default_factory=new_id)
    pitch: Pitch
    start_s: float = Field(ge=0)
    duration_s: float = Field(gt=0)
    pos: Rational | None = None
    duration: Rational | None = None
    velocity: int = Field(default=80, ge=1, le=127)
    voice: int = 1
    role: str | None = None
    chord_id: str | None = None
    chord_tone: Literal["root", "3rd", "5th", "7th", "tension", "non_chord"] | None = None
    confidence: Confidence
    confidence_detail: ConfidenceDetail | None = None
    source: Source
    flags: list[str] = []
    staff: int = 1
    origin: NoteOrigin | None = None


class Voice(_M):
    id: str = Field(default_factory=new_id)
    number: int
    role: str | None = None
    events: list[Note]

    @model_validator(mode="after")
    def _sorted(self) -> Voice:
        times = [e.start_s for e in self.events]
        if times != sorted(times):
            raise ValueError("voice events must be sorted by start_s")
        return self


class Part(_M):
    id: str = Field(default_factory=new_id)
    name: str
    instrument_id: str | None = None
    member_id: str | None = None
    roles_by_section: list[str] = []
    source_stem: StemKind | None = None
    transcriber: str | None = None
    voices: list[Voice]
    midi_program: int | None = None


class MusicalLayer(_M):
    id: str = Field(default_factory=new_id)
    kind: Literal["melody", "countermelody", "bass", "harmony", "inner_voice", "rhythm", "percussion", "pad"]
    part_id: str
    note_ids: list[str]
    confidence: Confidence
    source: Source


class GlobalInfo(_M):
    duration_s: float
    tempo_map: list[TempoEvent]
    beat_grid: list[Beat]
    time_signatures: list[TimeSignatureEvent]
    key_map: list[KeyEvent]
    measures: list[Measure]
    sections: list[Section]
    chords: list[ChordEvent]

    @model_validator(mode="after")
    def _invariants(self) -> GlobalInfo:
        tm = [t.time_s for t in self.tempo_map]
        if tm != sorted(tm):
            raise ValueError("tempo_map must be sorted by time_s")
        if self.tempo_map and abs(self.tempo_map[0].time_s) > 1e-9:
            raise ValueError("first tempo event must be at time_s = 0")
        return self


class ArrangementMetadata(_M):
    analysis_ir_id: str | None
    mode: Literal["preservation", "preservation_skeleton", "rearrangement"]
    engine_version: str
    settings: dict[str, object]
    ensemble: list[dict[str, object]]
    plan: dict[str, object]
    plan_source: Literal["llm", "rules", "llm+rules", "rules+user", "llm+user"]
    transposition_semitones: int = 0
    tempo_scale: float = 1.0
    fidelity_metrics: dict[str, object] = {}
    seed: int = 0
    source_kind: Literal["analysis", "oracle"] = "analysis"


class IRDocument(_M):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    id: str = Field(default_factory=new_id)
    stage: Literal["analysis", "arranged"] = "analysis"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    provenance: Provenance
    global_: GlobalInfo = Field(alias="global")
    parts: list[Part]
    layers: list[MusicalLayer] = []
    diagnostics: dict[str, object] = {}
    arrangement: ArrangementMetadata | None = None

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _arranged_invariants(self) -> IRDocument:
        if self.stage == "arranged":
            if self.arrangement is None:
                raise ValueError("stage=arranged requires arrangement metadata")
            for p in self.parts:
                if not p.instrument_id:
                    raise ValueError("stage=arranged: every part needs instrument_id")
                if any(n.origin is None for v in p.voices for n in v.events):
                    raise ValueError("stage=arranged: every note needs origin")
        return self

    def canonical_json(self) -> str:
        return json.dumps(self.model_dump(mode="json", by_alias=True), sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False)  # fmt: skip

    def content_hash(self) -> str:
        d = self.model_dump(mode="json", by_alias=True)
        d.pop("created_at", None)
        d.pop("id", None)
        return hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def all_notes(self) -> list[Note]:
        return [n for p in self.parts for v in p.voices for n in v.events]
