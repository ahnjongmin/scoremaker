"use client";

import clsx from "clsx";
import { CheckCircle2, Circle, Loader2, MinusCircle, XCircle } from "lucide-react";
import { STEP_LABELS } from "@/lib/music";
import type { JobStep } from "@/lib/types";

export function StepRow({ step }: { step: JobStep }) {
  const info = STEP_LABELS[step.key] ?? { title: step.key, desc: "" };
  const Icon = { pending: Circle, running: Loader2, succeeded: CheckCircle2, failed: XCircle, skipped: MinusCircle }[step.status] ?? Circle;
  const dur = step.started_at && step.finished_at ? (new Date(step.finished_at).getTime() - new Date(step.started_at).getTime()) / 1000 : null;
  return (
    <li className="flex items-center gap-4 px-5 py-3" data-testid={`step-${step.key}`} data-status={step.status}>
      <Icon className={clsx("size-5 shrink-0",
        step.status === "running" && "animate-spin text-accent-400",
        step.status === "succeeded" && "text-emerald-400",
        step.status === "failed" && "text-red-400",
        (step.status === "pending" || step.status === "skipped") && "text-ink-600")} aria-label={step.status} />
      <div className="min-w-0 flex-1">
        <p className={clsx("text-sm font-medium", step.status === "pending" && "text-ink-400")}>{info.title}</p>
        <p className="truncate text-xs text-ink-400">{info.desc}</p>
      </div>
      {step.execution_mode === "mock" && <span className="font-mono text-[10px] tracking-widest text-amber-300/80">MOCK</span>}
      {dur !== null && <span className="w-12 text-right font-mono text-xs text-ink-400 tabular-nums">{dur.toFixed(1)}s</span>}
    </li>
  );
}
