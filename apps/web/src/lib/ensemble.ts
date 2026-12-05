import type { Difficulty, InstrumentProfile, MemberConfig, PitchRange, Role } from "./types";

export interface MemberDraft {
  key: string;
  instrument_id: string;
  label: string;
  players: number;
  difficulty: Difficulty;
  role?: Role;
  range?: PitchRange;
  comfortable?: PitchRange;
  max_simultaneous?: number;
  techniques?: string[];
}

let seq = 0;
export const newKey = () => `m${Date.now().toString(36)}${(seq++).toString(36)}`;

export function techniquesFor(p: InstrumentProfile, level: Difficulty): string[] {
  const v = p.techniques.by_level[level];
  return v === "all" || v === undefined ? [...p.techniques.available] : [...v];
}

export function defaults(p: InstrumentProfile, d: Pick<MemberDraft, "difficulty" | "range">) {
  const range = d.range ?? p.range.absolute;
  const c = p.range.comfortable_by_level[d.difficulty];
  let lo = Math.max(c.min, range.min);
  let hi = Math.min(c.max, range.max);
  if (lo > hi) [lo, hi] = [range.min, range.max];
  return {
    range: p.range.absolute,
    comfortable: { min: lo, max: hi },
    max_simultaneous: p.polyphony.by_level[d.difficulty],
    techniques: techniquesFor(p, d.difficulty),
    role: p.default_role,
  };
}

export function effective(p: InstrumentProfile, d: MemberDraft) {
  const def = defaults(p, d);
  return {
    range: d.range ?? def.range,
    comfortable: d.comfortable ?? def.comfortable,
    max_simultaneous: d.max_simultaneous ?? def.max_simultaneous,
    techniques: d.techniques ?? def.techniques,
    role: d.role ?? def.role,
  };
}

const sameRange = (a?: PitchRange, b?: PitchRange) => !!a && !!b && a.min === b.min && a.max === b.max;
const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));

export function toConfig(p: InstrumentProfile, d: MemberDraft): MemberConfig {
  const def = defaults(p, d);
  const overrides: NonNullable<MemberConfig["overrides"]> = {};
  if (d.range && !sameRange(d.range, def.range)) overrides.range = d.range;
  if (d.comfortable && !sameRange(d.comfortable, def.comfortable)) overrides.comfortable = d.comfortable;
  if (d.max_simultaneous !== undefined && d.max_simultaneous !== def.max_simultaneous)
    overrides.max_simultaneous = d.max_simultaneous;
  if (d.techniques && !sameSet(d.techniques, def.techniques)) overrides.techniques_allowed = d.techniques;
  return {
    instrument_id: d.instrument_id,
    label: d.label.trim() || null,
    players: d.players,
    difficulty: d.difficulty,
    role: d.role ?? null,
    overrides,
  };
}

export function fromConfig(cfg: Record<string, unknown>): MemberDraft {
  const c = cfg as MemberConfig & { overrides?: Record<string, unknown> };
  const o = (c.overrides ?? {}) as {
    range?: PitchRange;
    comfortable?: PitchRange;
    max_simultaneous?: number;
    techniques_allowed?: string[];
  };
  return {
    key: newKey(),
    instrument_id: c.instrument_id,
    label: c.label ?? "",
    players: c.players ?? 1,
    difficulty: (c.difficulty ?? "intermediate") as Difficulty,
    role: (c.role ?? undefined) as Role | undefined,
    range: o.range ?? undefined,
    comfortable: o.comfortable ?? undefined,
    max_simultaneous: o.max_simultaneous ?? undefined,
    techniques: o.techniques_allowed ?? undefined,
  };
}

export const PRESETS: { name: string; members: { instrument_id: string; label?: string; role?: Role }[] }[] = [
  {
    name: "현악 4중주",
    members: [
      { instrument_id: "violin", label: "Violin I", role: "melody" },
      { instrument_id: "violin", label: "Violin II", role: "harmony_rhythmic" },
      { instrument_id: "viola" },
      { instrument_id: "cello" },
    ],
  },
  { name: "피아노 트리오", members: [{ instrument_id: "violin" }, { instrument_id: "cello" }, { instrument_id: "piano" }] },
  {
    name: "플루트 4중주",
    members: [{ instrument_id: "flute" }, { instrument_id: "violin", role: "countermelody" }, { instrument_id: "viola" }, { instrument_id: "cello" }],
  },
  {
    name: "실내악 5중주",
    members: [
      { instrument_id: "flute", role: "countermelody" },
      { instrument_id: "violin", role: "melody" },
      { instrument_id: "viola" },
      { instrument_id: "cello" },
      { instrument_id: "piano" },
    ],
  },
  {
    name: "팝 밴드 (보컬)",
    members: [
      { instrument_id: "voice_soprano", label: "Vocal", role: "melody" },
      { instrument_id: "acoustic_guitar", role: "harmony_rhythmic" },
      { instrument_id: "piano" },
      { instrument_id: "electric_bass", role: "bass" },
    ],
  },
  {
    name: "목관 5중주",
    members: [
      { instrument_id: "flute" },
      { instrument_id: "oboe" },
      { instrument_id: "clarinet_bb" },
      { instrument_id: "horn_f" },
      { instrument_id: "cello", role: "bass" },
    ],
  },
  {
    name: "혼성 4부 합창",
    members: [
      { instrument_id: "voice_soprano", role: "melody" },
      { instrument_id: "voice_alto" },
      { instrument_id: "voice_tenor" },
      { instrument_id: "voice_bass", role: "bass" },
    ],
  },
  { name: "초급 듀오 (바이올린+피아노)", members: [{ instrument_id: "violin", role: "melody" }, { instrument_id: "piano" }] },
];
