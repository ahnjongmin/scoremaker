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
