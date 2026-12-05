import type { components } from "./api-schema";

type S = components["schemas"];
export type User = S["UserOut"];
export type Project = S["ProjectOut"];
export type ProjectList = S["ProjectList"];
export type Asset = S["AssetOut"];
export type Job = S["JobOut"];
export type JobDetail = S["JobDetailOut"];
export type JobStep = S["StepOut"];
export type ArtifactInfo = S["ArtifactOut"];
export type Instrument = S["InstrumentOut"];
export type Ensemble = S["EnsembleOut"];
export type EnsembleMember = S["EnsembleMemberOut"];
export type MemberConfig = S["MemberConfig"];
export type Arrangement = S["ArrangementOut"];
export type ArrangementSettings = S["ArrangementSettings"];
export type Difficulty = MemberConfig["difficulty"] & string;
export type Role = NonNullable<MemberConfig["role"]>;

/** Instrument profile JSON as stored in the DB (docs/INSTRUMENT_DATABASE.md §3). */
export interface PitchRange {
  min: number;
  max: number;
}
export interface InstrumentProfile {
  id: string;
  version: number;
  family: string;
  names: Record<string, string>;
  abbrev: Record<string, string>;
  midi_program: number;
  transposition: { chromatic: number; diatonic: number; octave_display: number };
  clefs: { default: string; allowed: string[] };
  range: {
    absolute: PitchRange;
    professional: PitchRange;
    comfortable_by_level: Record<Difficulty, PitchRange>;
    sweet_spot: PitchRange;
  };
  polyphony: { max_simultaneous: number; sustained_max: number; by_level: Record<Difficulty, number> };
  techniques: { available: string[]; by_level: Record<Difficulty, string[] | "all"> };
  roles_suitable: Role[];
  default_role: Role;
  breath?: { max_phrase_seconds: Record<Difficulty, number> } | null;
  keyboard?: { max_notes_per_hand: number; hand_span_semitones: Record<Difficulty, number> } | null;
}

export interface ResolvedMember {
  instrument_id: string;
  label: string;
  players: number;
  difficulty: Difficulty;
  role: Role;
  range: PitchRange;
  comfortable: PitchRange;
  max_simultaneous: number;
  techniques: string[];
}

// ---------------------------------------------------------------- Phase 2 analysis (job.result / IR JSON)
export type Alt = [string, number];

export interface TranscriptionStats {
  note_count: number;
  polyphony_mean: number;
  polyphony_max: number;
  polyphony_hist?: Record<string, number>;
  pitch_min: number | null;
  pitch_max: number | null;
  confidence_mean: number | null;
}

export interface TranscriptionResult {
  model: string;
  model_version: string;
  kind: "polyphonic" | "monophonic";
  stem: string;
  runtime_s: number;
  params: Record<string, unknown> & { role?: string };
  stats: TranscriptionStats;
}

export interface AnalysisError {
  step: string;
  code: string;
  message: string;
  fatal: string;
}

export interface AnalysisSummary {
  is_test_data: boolean;
  pipeline: string;
  input_class: string;
  duration_s: number;
  preprocess: {
    source: { codec: string | null; sample_rate: number; channels: number; bit_rate: number | null; duration_s: number };
    channel_layout: string;
    loudness_lufs_in: number | null;
    normalization_gain_db: number;
    peak_dbfs: number;
    clipping_ratio: number;
    warnings: string[];
  };
  separation: {
    enabled: boolean;
    model?: string;
    runtime_s?: number;
    reconstruction_snr_db?: number;
    input_class?: string;
    quality?: Record<string, { energy_share: number; presence: number; leakage: number }>;
  };
  analysis: {
    bpm: number;
    bpm_confidence: number;
    bpm_alternatives: [number, number][];
    time_signature: string;
    meter_confidence: number;
    key: string;
    key_confidence: number;
    key_alternatives: Alt[];
    chord_summary: { count: number; unique: string[]; confidence_mean: number | null };
    rhythm: Record<string, unknown>;
  };
  transcription: {
    primary: Record<string, string>;
    results: TranscriptionResult[];
    comparison: Record<string, Record<string, Record<string, number>>>;
    ir_note_count: number;
    low_confidence_notes: number;
  };
  confidence_calibrated: boolean;
  errors: AnalysisError[];
  ir_content_hash: string;
}

export interface IRNote {
  id: string;
  pitch: { midi: number; cents: number };
  start_s: number;
  duration_s: number;
  velocity: number;
  role: string | null;
  confidence: number;
  chord_tone: string | null;
  flags: string[];
}

export interface IRDocument {
  schema_version: string;
  stage: string;
  provenance: {
    pipeline_version: string;
    input_class: string | null;
    adapters: { name: string; version: string; step: string; duration_ms: number | null; degraded: boolean; error: string | null }[];
    sources: { role: string; stem: string | null; artifact_key: string | null; quality: Record<string, number> | null }[];
  };
  global: {
    duration_s: number;
    tempo_map: { time_s: number; bpm: number; confidence: number }[];
    beat_grid: { time_s: number; is_downbeat: boolean; confidence: number }[];
    time_signatures: { numerator: number; denominator: number; confidence: number }[];
    key_map: { tonic: string; mode: string; confidence: number; alternatives: Alt[] }[];
    sections: { id: string; label: string; function: string; function_confidence: number; start_s: number; end_s: number; confidence: number }[];
    chords: { id: string; time_s: number; end_s: number; label: string; root: string | null; quality: string; bass: string | null; roman: string | null; confidence: number; alternatives: Alt[] }[];
  };
  parts: { id: string; name: string; source_stem: string | null; transcriber: string | null; voices: { role: string | null; events: IRNote[] }[] }[];
  layers: { kind: string; part_id: string; note_ids: string[]; confidence: number }[];
}
