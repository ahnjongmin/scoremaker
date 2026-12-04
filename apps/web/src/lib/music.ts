import type { Difficulty, Role } from "./types";

const NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];

export function noteName(midi: number): string {
  return `${NAMES[((midi % 12) + 12) % 12]}${Math.floor(midi / 12) - 1}`;
}

export function noteOptions(min: number, max: number): { value: number; label: string }[] {
  const out = [];
  for (let m = min; m <= max; m++) out.push({ value: m, label: noteName(m) });
  return out;
}

export const DIFFICULTIES: { value: Difficulty; label: string }[] = [
  { value: "beginner", label: "초급" },
  { value: "intermediate", label: "중급" },
  { value: "advanced", label: "고급" },
  { value: "professional", label: "전문가" },
];

export const ROLE_LABELS: Record<Role, string> = {
  melody: "멜로디",
  countermelody: "대선율",
  bass: "베이스",
  harmony_pad: "화성 (지속음)",
  harmony_rhythmic: "화성 (리듬)",
  arpeggio: "아르페지오",
  inner_voice: "내성",
  doubling: "중복(더블링)",
  fill: "필인",
};

export const TECHNIQUE_LABELS: Record<string, string> = {
  arco: "아르코",
  pizzicato: "피치카토",
  legato: "레가토",
  staccato: "스타카토",
  spiccato: "스피카토",
  tremolo: "트레몰로",
  double_stop: "더블스톱",
  trill: "트릴",
  con_sordino: "약음기",
  col_legno: "콜 레뇨",
  sul_ponticello: "술 폰티첼로",
  sul_tasto: "술 타스토",
  harmonic_natural: "자연 하모닉스",
  harmonic_artificial: "인공 하모닉스",
  glissando: "글리산도",
  thumb_position: "엄지 포지션",
  double_tongue: "더블 텅잉",
  triple_tongue: "트리플 텅잉",
  flutter_tongue: "플러터 텅잉",
  pedal: "페달",
  una_corda: "우나 코르다",
  arpeggiated_chord: "분산화음",
};

export const FAMILY_LABELS: Record<string, string> = {
  strings_bowed: "현악기",
  woodwind: "목관악기",
  keyboard: "건반악기",
  brass: "금관악기",
};

export const STEP_LABELS: Record<string, { title: string; desc: string }> = {
  preprocess: { title: "전처리", desc: "포맷 변환 · 음량 정규화" },
  separate: { title: "음원 분리", desc: "보컬 / 베이스 / 드럼 / 기타 스템" },
  beats: { title: "비트 · 템포", desc: "템포 맵, 다운비트, 박자표" },
  key_chord: { title: "조성 · 코드", desc: "조성과 코드 진행 추정" },
  transcribe: { title: "채보", desc: "멜로디 · 베이스 · 화성 음표 추출" },
  arrange: { title: "편곡", desc: "편성에 맞춘 성부 배분" },
  validate: { title: "검증", desc: "음역 · 연주 가능성 검사" },
  export: { title: "내보내기", desc: "MusicXML · MIDI 생성" },
};

export const MODE_INFO = {
  preservation: {
    title: "원곡 보존",
    sub: "Original Preservation",
    desc: "멜로디·화성·리듬·구조를 그대로 유지하고 악기 음역에 맞게 재배치합니다.",
  },
  preservation_skeleton: {
    title: "골격 보존",
    sub: "Skeleton Preservation",
    desc: "멜로디·베이스·코드 골격만 보존합니다. 여러 악기가 섞인 합주 음원에 권장됩니다.",
  },
  rearrangement: {
    title: "AI 재편곡",
    sub: "AI Re-arrangement",
    desc: "원곡의 정체성을 유지하면서 새로운 보이싱, 대선율, 반주 패턴을 생성합니다.",
  },
} as const;

export const STYLE_LABELS: Record<string, string> = {
  classical_chamber: "클래식 실내악",
  romantic: "낭만주의",
  baroque: "바로크",
  pop_ballad: "팝 발라드",
  film: "영화음악",
  minimal: "미니멀",
  jazz_light: "라이트 재즈",
};

export const KEYS = ["C", "C#", "Db", "D", "Eb", "E", "F", "F#", "Gb", "G", "Ab", "A", "Bb", "B"].flatMap((t) => [
  `${t} major`,
  `${t} minor`,
]);

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function formatDuration(s: number | null | undefined): string {
  if (s == null) return "—";
  const m = Math.floor(s / 60);
  return `${m}:${String(Math.round(s % 60)).padStart(2, "0")}`;
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleString("ko-KR", { dateStyle: "medium", timeStyle: "short" });
}
