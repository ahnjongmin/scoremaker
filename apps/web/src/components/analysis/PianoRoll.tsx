"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { noteName } from "@/lib/music";
import type { IRDocument, IRNote } from "@/lib/types";

const ROLE_COLOR: Record<string, string> = {
  melody: "#fbbf24", // amber
  bass: "#38bdf8", // sky
  harmony: "#a78bfa", // violet
};

export interface RollPart {
  id: string;
  name: string;
  role: string;
  notes: IRNote[];
}

export function partsFromIR(ir: IRDocument): RollPart[] {
  const out: RollPart[] = [];
  for (const p of ir.parts) {
    const role = p.voices[0]?.role ?? "harmony";
    let notes = p.voices.flatMap((v) => v.events);
    // Layers derived from this part (e.g. skyline melody / lowest-line bass on instrumental input) get their own
    // track so they are coloured by their musical role.
    for (const layer of ir.layers ?? []) {
      if (layer.part_id !== p.id || layer.kind === role) continue;
      const ids = new Set(layer.note_ids);
      const picked = notes.filter((n) => ids.has(n.id));
      if (!picked.length) continue;
      notes = notes.filter((n) => !ids.has(n.id));
      const label = layer.kind === "melody" ? "Melody (skyline, 파생)" : layer.kind === "bass" ? "Bass (최저음, 파생)" : layer.kind;
      out.push({ id: `${p.id}:${layer.kind}`, name: label, role: layer.kind, notes: picked });
    }
    out.unshift({ id: p.id, name: p.name, role, notes });
  }
  return out;
}

/**
 * Canvas piano roll of the analysis IR. Opacity = note confidence; low-confidence notes get a red outline.
 * Beats/downbeats, section bands and chord labels share the time axis. ``time`` drives the playhead.
 */
export function PianoRoll({
  ir,
  parts,
  hidden,
  time,
  onSeek,
}: {
  ir: IRDocument;
  parts: RollPart[];
  hidden: Set<string>;
  time: number;
  onSeek: (t: number) => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const [pxPerSec, setPxPerSec] = useState(60);
  const [hover, setHover] = useState<{ x: number; y: number; n: IRNote; part: string } | null>(null);
  const dur = ir.global.duration_s;
  const visible = parts.filter((p) => !hidden.has(p.id));
  const { lo, hi } = useMemo(() => {
    const ps = visible.flatMap((p) => p.notes.map((n) => n.pitch.midi));
    return ps.length ? { lo: Math.min(...ps) - 2, hi: Math.max(...ps) + 2 } : { lo: 36, hi: 84 };
  }, [visible]);
  const rowH = 6;
  const top = 34; // chord + section lanes
  const width = Math.max(600, Math.ceil(dur * pxPerSec));
  const height = top + (hi - lo + 1) * rowH;

  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const dpr = window.devicePixelRatio || 1;
    c.width = width * dpr;
    c.height = height * dpr;
    const g = c.getContext("2d")!;
    g.scale(dpr, dpr);
    g.fillStyle = "#0b0d12";
    g.fillRect(0, 0, width, height);
    // pitch rows (C rows highlighted)
    for (let p = lo; p <= hi; p++) {
      const y = top + (hi - p) * rowH;
      if (p % 12 === 0) {
        g.fillStyle = "#151925";
        g.fillRect(0, y, width, rowH);
        g.fillStyle = "#5b6475";
        g.font = "9px ui-monospace, monospace";
        g.fillText(noteName(p), 2, y + rowH - 1);
      }
    }
    // sections
    const palette = ["#1e293b", "#1f2a1f", "#2a1f2a", "#2a261c", "#1c2a2a", "#2a1c1c"];
    const labels = Array.from(new Set(ir.global.sections.map((s) => s.label)));
    for (const s of ir.global.sections) {
      g.fillStyle = palette[labels.indexOf(s.label) % palette.length]!;
      g.fillRect(s.start_s * pxPerSec, 0, (s.end_s - s.start_s) * pxPerSec, 14);
      g.fillStyle = "#cbd5e1";
      g.font = "10px ui-sans-serif, system-ui";
      g.fillText(`${s.label}${s.function !== "other" ? ` · ${s.function}` : ""}`, s.start_s * pxPerSec + 3, 11);
    }
    // chords
    for (const ch of ir.global.chords) {
      if (!ch.root) continue;
      const x = ch.time_s * pxPerSec;
      g.fillStyle = `rgba(148,163,184,${0.25 + 0.6 * ch.confidence})`;
      g.font = "10px ui-monospace, monospace";
      g.fillText(ch.label.replace(":maj", "").replace(":min", "m"), x + 2, 28);
      g.fillStyle = "#334155";
      g.fillRect(x, 16, 1, 16);
    }
    // beats
    for (const b of ir.global.beat_grid) {
      g.fillStyle = b.is_downbeat ? "rgba(148,163,184,0.28)" : "rgba(148,163,184,0.08)";
      g.fillRect(b.time_s * pxPerSec, top, 1, height - top);
    }
    // notes
    for (const part of visible) {
      const color = ROLE_COLOR[part.role] ?? "#94a3b8";
      for (const n of part.notes) {
        if (n.pitch.midi < lo || n.pitch.midi > hi) continue;
        const x = n.start_s * pxPerSec;
        const w = Math.max(2, n.duration_s * pxPerSec);
        const y = top + (hi - n.pitch.midi) * rowH;
        g.globalAlpha = 0.25 + 0.75 * n.confidence;
        g.fillStyle = color;
        g.fillRect(x, y + 0.5, w, rowH - 1);
        g.globalAlpha = 1;
        if (n.flags.includes("low_confidence")) {
          g.strokeStyle = "#f87171";
          g.lineWidth = 1;
          g.strokeRect(x + 0.5, y + 0.5, w - 1, rowH - 1);
        }
      }
    }
  }, [ir, visible, lo, hi, pxPerSec, width, height]);

  // keep playhead in view while playing
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const x = time * pxPerSec;
    if (x < el.scrollLeft || x > el.scrollLeft + el.clientWidth - 40) el.scrollLeft = Math.max(0, x - 80);
  }, [time, pxPerSec]);

  function noteAt(x: number, y: number) {
    const t = x / pxPerSec;
    const p = hi - Math.floor((y - top) / rowH);
    for (const part of visible) {
      const n = part.notes.find((n) => n.pitch.midi === p && n.start_s <= t && t <= n.start_s + n.duration_s);
      if (n) return { n, part: part.name };
    }
    return null;
  }

  return (
    <div>
      <div className="mb-2 flex items-center gap-3 text-xs text-ink-400">
        <label className="flex items-center gap-2">
          확대
          <input type="range" min={20} max={240} step={10} value={pxPerSec} onChange={(e) => setPxPerSec(Number(e.target.value))} aria-label="가로 확대" />
        </label>
        <span className="ml-auto flex flex-wrap items-center gap-3">
          {Object.entries(ROLE_COLOR).map(([r, c]) => (
            <span key={r} className="flex items-center gap-1"><span className="inline-block size-2.5 rounded-sm" style={{ background: c }} />{{ melody: "멜로디", bass: "베이스", harmony: "화성" }[r]}</span>
          ))}
          <span className="flex items-center gap-1"><span className="inline-block size-2.5 rounded-sm border border-red-400" />저신뢰 음표</span>
          <span>진하기 = 신뢰도</span>
        </span>
      </div>
      <div ref={scroller} className="relative overflow-x-auto rounded-md border border-ink-800" data-testid="piano-roll">
        <div className="relative" style={{ width, height }}>
          <canvas
            ref={canvas}
            style={{ width, height }}
            className="block cursor-crosshair"
            onClick={(e) => onSeek(e.nativeEvent.offsetX / pxPerSec)}
            onMouseMove={(e) => {
              const { offsetX: x, offsetY: y } = e.nativeEvent;
              const hit = noteAt(x, y);
              setHover(hit ? { x, y, ...hit } : null);
            }}
            onMouseLeave={() => setHover(null)}
          />
          <div className="pointer-events-none absolute top-0 bottom-0 w-px bg-accent-400" style={{ left: time * pxPerSec }} />
          {hover && (
            <div className="pointer-events-none absolute z-10 rounded border border-ink-700 bg-ink-950/95 px-2 py-1 text-[11px] text-ink-100 shadow"
              style={{ left: hover.x + 12, top: Math.max(0, hover.y - 30) }}>
              {noteName(hover.n.pitch.midi)} · {hover.n.start_s.toFixed(2)}s · {(hover.n.duration_s * 1000).toFixed(0)}ms · 신뢰도 {(hover.n.confidence * 100).toFixed(0)}%
              <span className="block text-ink-400">{hover.part}{hover.n.chord_tone ? ` · ${hover.n.chord_tone}` : ""}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
