"use client";

import { useMemo, useState } from "react";

/** Before/after piano roll from arrangement-report.json `notes_view` (12 ticks = 1 beat). */
export interface NotesView {
  ticks_per_beat: number;
  beats_per_bar: number;
  n_measures: number;
  transpose: number;
  original: Record<"melody" | "bass" | "harmony", [number, number, number][]>;
  arranged: { label: string; instrument_id: string; notes: [number, number, number, string, string][] }[];
  sections: { label: string; start_measure: number; end_measure: number }[];
  chords: { start: number; end: number; label: string }[];
}

const LAYER_COLOR: Record<string, string> = { melody: "#f59e0b", bass: "#38bdf8", harmony: "#a78bfa" };
const PART_COLORS = ["#f59e0b", "#34d399", "#38bdf8", "#f472b6", "#a78bfa", "#fb923c", "#22d3ee", "#facc15", "#c084fc"];
const NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const W = 920;
const LABEL_W = 36;

type Bar = { start: number; dur: number; pitch: number; color: string; dashed?: boolean; title: string };

function Roll({ bars, lo, hi, t0, t1, mt, title, height }: {
  bars: Bar[]; lo: number; hi: number; t0: number; t1: number; mt: number; title: string; height: number;
}) {
  const rows = hi - lo + 1;
  const rh = height / rows;
  const sx = (W - LABEL_W) / (t1 - t0);
  const x = (t: number) => LABEL_W + (t - t0) * sx;
  const y = (p: number) => (hi - p) * rh;
  const measureLines = [];
  for (let t = Math.ceil(t0 / mt) * mt; t <= t1; t += mt) measureLines.push(t);
  return (
    <figure className="space-y-1">
      <figcaption className="text-xs text-ink-400">{title}</figcaption>
      <svg viewBox={`0 0 ${W} ${height}`} className="w-full rounded border border-ink-800 bg-ink-950" role="img" aria-label={title}>
        {Array.from({ length: rows }, (_, i) => hi - i).map((p) =>
          p % 12 === 0 ? (
            <g key={p}>
              <line x1={LABEL_W} x2={W} y1={y(p) + rh} y2={y(p) + rh} stroke="#27272a" />
              <text x={2} y={y(p) + rh - 1} fontSize={9} fill="#71717a">{`C${Math.floor(p / 12) - 1}`}</text>
            </g>
          ) : null,
        )}
        {measureLines.map((t) => (
          <line key={t} x1={x(t)} x2={x(t)} y1={0} y2={height} stroke="#3f3f46" strokeDasharray="2 3" />
        ))}
        {bars.map((b, i) => (
          <rect key={i} x={x(Math.max(b.start, t0))} y={y(b.pitch) + 0.5}
            width={Math.max(1.5, (Math.min(b.start + b.dur, t1) - Math.max(b.start, t0)) * sx - 1)} height={Math.max(1.5, rh - 1)}
            rx={1} fill={b.dashed ? "transparent" : b.color} fillOpacity={0.85} stroke={b.color} strokeWidth={b.dashed ? 1.2 : 0}>
            <title>{b.title}</title>
          </rect>
        ))}
      </svg>
    </figure>
  );
}

export function PianoRoll({ view }: { view: NotesView }) {
  const mt = view.ticks_per_beat * view.beats_per_bar;
  const span = Math.min(8, view.n_measures);
  const [m0, setM0] = useState(0);
  const t0 = m0 * mt;
  const t1 = (m0 + span) * mt;
  const [hidden, setHidden] = useState<Set<number>>(new Set());

  const { orig, arr, lo, hi } = useMemo(() => {
    const vis = (s: number, d: number) => s < t1 && s + d > t0;
    const name = (p: number) => `${NAMES[p % 12]}${Math.floor(p / 12) - 1}`;
    const orig: Bar[] = [];
    for (const layer of ["harmony", "bass", "melody"] as const)
      for (const [s, d, p] of view.original[layer] ?? [])
        if (vis(s, d)) orig.push({ start: s, dur: d, pitch: p, color: LAYER_COLOR[layer]!, title: `원곡 ${layer} ${name(p)}` });
    const arr: Bar[] = [];
    view.arranged.forEach((part, i) => {
      if (hidden.has(i)) return;
      for (const [s, d, p, layer, op] of part.notes)
        if (vis(s, d))
          arr.push({ start: s, dur: d, pitch: p, color: PART_COLORS[i % PART_COLORS.length]!, dashed: op.startsWith("generated"),
            title: `${part.label} · ${layer} · ${name(p)} · ${op}` });
    });
    const ps = [...orig, ...arr].map((b) => b.pitch);
    const lo = ps.length ? Math.min(...ps) - 1 : 48;
    const hi = ps.length ? Math.max(...ps) + 1 : 84;
    return { orig, arr, lo, hi };
  }, [view, t0, t1, hidden]);

  const sections = view.sections.filter((s) => s.end_measure > m0 && s.start_measure <= m0 + span);
  const chords = view.chords.filter((c) => c.start < t1 && c.end > t0);
  const h = Math.max(160, Math.min(320, (hi - lo + 1) * 6));

  return (
    <div className="space-y-3" data-testid="piano-roll">
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <label className="flex items-center gap-2">
          <span className="text-ink-400">마디</span>
          <input type="range" min={0} max={Math.max(0, view.n_measures - span)} value={m0} onChange={(e) => setM0(Number(e.target.value))}
            aria-label="표시 마디 시작" className="w-48 accent-amber-400" />
          <span className="font-mono">{m0 + 1}–{m0 + span} / {view.n_measures}</span>
        </label>
        <span className="text-ink-500">|</span>
        {sections.map((s, i) => (
          <span key={i} className="rounded border border-ink-700 px-1.5 py-0.5 font-mono">{s.label} {s.start_measure}–{s.end_measure}</span>
        ))}
      </div>
      <p className="flex flex-wrap gap-1 font-mono text-[11px] text-ink-300">
        {chords.map((c, i) => <span key={i} className="rounded bg-ink-850 px-1.5 py-0.5" title={`마디 ${Math.floor(c.start / mt) + 1}`}>{c.label}</span>)}
      </p>
      <Roll bars={orig} lo={lo} hi={hi} t0={t0} t1={t1} mt={mt} height={h}
        title={`원곡 (분석 결과를 마디 격자로 정렬${view.transpose ? `, ${view.transpose > 0 ? "+" : ""}${view.transpose}반음 이조 반영` : ""}) — 주황 멜로디 · 하늘 베이스 · 보라 화성`} />
      <Roll bars={arr} lo={lo} hi={hi} t0={t0} t1={t1} mt={mt} height={h} title="편곡 결과 (실음 높이) — 테두리만 있는 음은 새로 생성된 음" />
      <div className="flex flex-wrap gap-2 text-xs">
        {view.arranged.map((p, i) => (
          <button key={i} type="button" onClick={() => setHidden((h0) => { const n = new Set(h0); if (n.has(i)) n.delete(i); else n.add(i); return n; })}
            className="flex items-center gap-1.5 rounded border border-ink-700 px-2 py-1 hover:bg-ink-850" aria-pressed={!hidden.has(i)}>
            <span className="size-2.5 rounded-sm" style={{ background: hidden.has(i) ? "transparent" : PART_COLORS[i % PART_COLORS.length], border: `1px solid ${PART_COLORS[i % PART_COLORS.length]}` }} />
            {p.label} <span className="text-ink-500">{p.notes.length}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
