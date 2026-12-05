import { Badge } from "./ui";
import { MockBadge } from "./MockNotice";
import type { Job, Project } from "@/lib/types";

const JOB_TONE = {
  queued: ["info", "대기 중"],
  running: ["accent", "처리 중"],
  succeeded: ["success", "완료"],
  failed: ["danger", "실패"],
  cancelled: ["neutral", "취소됨"],
} as const;

export function JobStatusBadge({ job }: { job: Pick<Job, "status" | "execution_mode"> }) {
  const [tone, label] = JOB_TONE[job.status as keyof typeof JOB_TONE] ?? ["neutral", job.status];
  return (
    <span className="inline-flex items-center gap-1.5">
      <Badge tone={tone}>{label}</Badge>
      {job.execution_mode === "mock" && <MockBadge />}
    </span>
  );
}

export function projectStage(p: Project): { label: string; tone: "neutral" | "info" | "accent" | "success" | "danger" } {
  const s = p.progress;
  if (s.latest_job_status === "succeeded") return { label: "결과 있음", tone: "success" };
  if (s.latest_job_status === "running" || s.latest_job_status === "queued") return { label: "처리 중", tone: "accent" };
  if (s.latest_job_status === "failed") return { label: "실패", tone: "danger" };
  if (s.has_source && s.has_ensemble && s.has_settings) return { label: "처리 준비됨", tone: "info" };
  if (s.has_source) return { label: "설정 중", tone: "neutral" };
  return { label: "업로드 대기", tone: "neutral" };
}

/** Where to send the user when they open a project. */
export function nextStepHref(p: Project): string {
  const s = p.progress;
  const base = `/projects/${p.id}`;
  if (s.latest_job_status === "succeeded") return `${base}/result`;
  if (s.latest_job_status === "running" || s.latest_job_status === "queued") return `${base}/processing`;
  if (!s.has_source) return `${base}/upload`;
  const an = s.latest_analysis_status;
  if (!s.has_analysis || an === "running" || an === "queued") return `${base}/analysis`;
  if (!s.has_ensemble) return `${base}/instruments`;
  return `${base}/settings`;
}
