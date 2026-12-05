import clsx from "clsx";

export function confTone(c: number): string {
  return c >= 0.7 ? "bg-emerald-400" : c >= 0.4 ? "bg-amber-400" : "bg-red-400";
}

/** Model-derived confidence (not calibrated to accuracy yet: shown as a relative indicator). */
export function ConfidenceMeter({ value, label = "신뢰도", className }: { value: number | null | undefined; label?: string; className?: string }) {
  const v = Math.max(0, Math.min(1, value ?? 0));
  return (
    <div className={clsx("flex items-center gap-2", className)} title="모델 기반 상대 지표 (정확도로 보정되지 않음)">
      <span className="text-[11px] text-ink-400">{label}</span>
      <span className="h-1.5 w-20 overflow-hidden rounded-full bg-ink-800">
        <span className={clsx("block h-full rounded-full", confTone(v))} style={{ width: `${v * 100}%` }} />
      </span>
      <span className="w-8 font-mono text-[11px] tabular-nums text-ink-300">{Math.round(v * 100)}%</span>
    </div>
  );
}
