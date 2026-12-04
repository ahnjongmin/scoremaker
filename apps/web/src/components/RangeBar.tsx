import { noteName } from "@/lib/music";
import type { PitchRange } from "@/lib/types";

const LO = 21;
const HI = 108;
const pct = (m: number) => ((m - LO) / (HI - LO)) * 100;

/** Piano-keyboard-scaled visualisation of instrument / playable / comfortable ranges. */
export function RangeBar({ absolute, playable, comfortable }: { absolute: PitchRange; playable: PitchRange; comfortable: PitchRange }) {
  const seg = (r: PitchRange) => ({ left: `${pct(r.min)}%`, width: `${Math.max(0.8, pct(r.max) - pct(r.min))}%` });
  return (
    <div className="space-y-1">
      <div className="relative h-5 rounded bg-ink-950" aria-hidden>
        {[24, 36, 48, 60, 72, 84, 96].map((c) => (
          <div key={c} className="absolute inset-y-0 w-px bg-ink-800" style={{ left: `${pct(c)}%` }} />
        ))}
        <div className="absolute inset-y-1.5 rounded-sm bg-ink-700" style={seg(absolute)} />
        <div className="absolute inset-y-1 rounded-sm border border-ink-400/70" style={seg(playable)} />
        <div className="absolute inset-y-1.5 rounded-sm bg-accent-400/80" style={seg(comfortable)} />
        <div className="absolute inset-y-0 w-px bg-sky-400/70" style={{ left: `${pct(60)}%` }} title="C4" />
      </div>
      <div className="flex justify-between font-mono text-[10px] text-ink-600">
        <span>A0</span><span>C2</span><span>C4</span><span>C6</span><span>C8</span>
      </div>
      <p className="sr-only">
        연주 가능 음역 {noteName(playable.min)}–{noteName(playable.max)}, 편안한 음역 {noteName(comfortable.min)}–{noteName(comfortable.max)}
      </p>
    </div>
  );
}
