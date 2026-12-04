"use client";

import clsx from "clsx";
import { ArrowRight, CheckCircle2, Circle, Loader2, MinusCircle, XCircle } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { MockBanner } from "@/components/MockNotice";
import { useProject } from "@/components/project";
import { JobStatusBadge } from "@/components/status";
import { Button, Card, CardHeader, EmptyState, ErrorBox, ProgressBar, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { STEP_LABELS } from "@/lib/music";
import type { JobDetail, JobStep } from "@/lib/types";

const TERMINAL = ["succeeded", "failed", "cancelled"];

export default function ProcessingPage() {
  return (
    <Suspense fallback={<Spinner />}>
      <Processing />
    </Suspense>
  );
}

function Processing() {
  const { project, reload } = useProject();
  const params = useSearchParams();
  const jobId = params.get("job") ?? project.latest_job?.id ?? null;
  const [job, setJob] = useState<JobDetail | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [cancelling, setCancelling] = useState(false);
  const reloaded = useRef(false);

  useEffect(() => {
    if (!jobId) return;
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const j = await api<JobDetail>(`/jobs/${jobId}`);
        if (stop) return;
        setJob(j);
        if (TERMINAL.includes(j.status)) {
          if (!reloaded.current) {
            reloaded.current = true;
            void reload();
          }
          return;
        }
      } catch (e) {
        if (!stop) setError(e);
      }
      timer = setTimeout(tick, 1000);
    };
    void tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [jobId, reload]);

  async function cancel() {
    if (!job) return;
    setCancelling(true);
    try {
      await api(`/jobs/${job.id}/cancel`, { method: "POST" });
      setJob(await api<JobDetail>(`/jobs/${job.id}`));
      await reload();
    } catch (e) {
      setError(e);
    } finally {
      setCancelling(false);
    }
  }

  if (!jobId)
    return (
      <Card>
        <EmptyState icon={<Circle className="size-6" />} title="아직 실행한 작업이 없습니다" desc="편곡 설정을 저장하고 처리를 시작하세요."
          action={<Link href={`/projects/${project.id}/settings`} className="text-sm text-accent-400 hover:underline">편곡 설정으로 →</Link>} />
      </Card>
    );
  if (!job) return error ? <ErrorBox error={error} /> : <Spinner />;

  const running = !TERMINAL.includes(job.status);
  const current = job.steps.find((s) => s.status === "running");

  return (
    <div className="space-y-6">
      {job.execution_mode === "mock" && <MockBanner compact />}
      <Card>
        <CardHeader
          title={<span className="flex items-center gap-2">작업 진행 상태 <JobStatusBadge job={job} /></span>}
          sub={`${job.pipeline_name} v${job.pipeline_version} · 시작 ${new Date(job.created_at).toLocaleTimeString("ko-KR")}`}
          action={running ? <Button variant="danger" size="sm" onClick={() => void cancel()} loading={cancelling}>작업 취소</Button> : null}
        />
        <div className="space-y-2 p-5">
          <div className="flex items-baseline justify-between">
            <p className="text-sm text-ink-300">
              {job.status === "queued" ? "대기열에서 순서를 기다리는 중…" : current ? `${STEP_LABELS[current.key]?.title ?? current.key} 진행 중…` : job.status === "succeeded" ? "모든 단계가 완료되었습니다." : job.status === "failed" ? "처리 중 오류가 발생했습니다." : "작업이 취소되었습니다."}
            </p>
            <p className="font-mono text-2xl font-semibold tabular-nums" data-testid="job-progress">{Math.round(Number(job.progress))}%</p>
          </div>
          <ProgressBar value={Number(job.progress)} tone={job.status === "failed" ? "danger" : job.status === "succeeded" ? "success" : "accent"} />
          <p className="text-xs text-ink-400">처리는 서버의 작업 큐에서 진행됩니다. 이 페이지를 닫아도 작업은 계속됩니다.</p>
        </div>
        <ol className="divide-y divide-ink-800 border-t border-ink-800">
          {job.steps.map((st) => <StepRow key={st.key} step={st} />)}
        </ol>
      </Card>
      {job.status === "failed" && <ErrorBox error={`${job.error_message ?? "처리 실패"} (${job.error_code})`} />}
      {job.status === "succeeded" && (
        <div className="flex justify-end">
          <Link href={`/projects/${project.id}/result`} className="inline-flex h-11 items-center gap-2 rounded-md bg-accent-400 px-5 text-sm font-medium text-ink-950 hover:bg-accent-300" data-testid="go-result">
            결과 보기 <ArrowRight className="size-4" />
          </Link>
        </div>
      )}
      {(job.status === "failed" || job.status === "cancelled") && (
        <div className="flex justify-end">
          <Link href={`/projects/${project.id}/settings`} className="text-sm text-accent-400 hover:underline">설정으로 돌아가 다시 실행 →</Link>
        </div>
      )}
    </div>
  );
}

function StepRow({ step }: { step: JobStep }) {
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
