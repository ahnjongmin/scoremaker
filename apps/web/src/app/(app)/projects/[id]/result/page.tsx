"use client";

import { Download, FileCode2, FileJson, FileMusic, Info, Music2, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { MockBadge, MockBanner } from "@/components/MockNotice";
import { type NotesView, PianoRoll } from "@/components/PianoRoll";
import { type Plan, PLAN_ROLE_LABELS, PlanEditor } from "@/components/PlanEditor";
import { useProject } from "@/components/project";
import { ScorePreview } from "@/components/ScorePreview";
import { JobStatusBadge } from "@/components/status";
import { Card, CardHeader, EmptyState, ErrorBox, Spinner } from "@/components/ui";
import { api, ApiError, downloadUrl } from "@/lib/api";
import { formatBytes, formatDate, MODE_INFO, ROLE_LABELS, STYLE_LABELS } from "@/lib/music";
import type { ArtifactInfo, Job, JobDetail, Role } from "@/lib/types";

const KIND = {
  musicxml: { label: "MusicXML 총보", icon: FileCode2, desc: "MuseScore · Sibelius · Finale 등에서 열기" },
  midi: { label: "MIDI", icon: FileMusic, desc: "DAW · 연습용 재생" },
  ir: { label: "편곡 IR (JSON)", icon: FileJson, desc: "Musical IR stage=arranged · 음표별 출처 포함" },
  analysis_json: { label: "편곡 리포트 (JSON)", icon: FileJson, desc: "계획 · 변경 이력 · 검증 · 지표" },
  pdf: { label: "PDF 악보", icon: FileMusic, desc: "" },
  audio: { label: "미리듣기 음원", icon: Music2, desc: "" },
} as Record<string, { label: string; icon: typeof FileMusic; desc: string }>;

type Num = number | null | undefined;
interface Summary {
  is_test_data?: boolean;
  notice?: string;
  analysis?: { bpm?: number; time_signature?: string; key?: string; chords?: string[]; measures?: number;
    sections?: { label: string; measures: number[] }[] };
  arrangement?: {
    mode?: keyof typeof MODE_INFO; style?: string; plan_source?: string; plan_variant?: string; rationale?: string[];
    key?: string; transpose_semitones?: number; measures?: number; plan?: Plan; plan_override_ignored?: string | null;
    constraints_applied?: string[];
    parts?: { label: string; instrument_id: string; role?: Role; roles_by_section?: string[]; notes?: number; is_keyboard?: boolean }[];
  };
  objective?: { value: number; terms: Record<string, number>; weights: Record<string, number>;
    candidates: { variant: string; objective: number }[] };
  fidelity?: Record<string, Num | Record<string, unknown>>;
  compliance?: { range_absolute?: Num; range_comfortable?: Num; min_note_value?: Num; unresolved_errors?: number;
    role_locks_honoured?: string; explicit_roles_honoured?: string; rest_constraint_violations?: number };
  validation?: { errors?: number; warnings?: number; note?: string; counts?: Record<string, number>; auto_fixes?: number;
    issues?: { rule: string; severity: string; part: string | null; measure: number | null; message: string; auto_fixed: boolean }[] };
  changes_summary?: Record<string, Record<string, number>>;
  quality_verified_by_listening?: boolean;
}

const PLAN_SOURCE: Record<string, string> = {
  rules: "규칙 기반 전략 (LLM 미사용)",
  "rules+user": "규칙 기반 + 사용자 수정",
};
const VARIANT: Record<string, string> = {
  default: "기본", alt_melody: "멜로디 담당 대안", alt_bass: "베이스 담당 대안", alt_texture: "텍스처 대안", user_edited: "사용자 수정",
};
const TERM: Record<string, string> = {
  similarity: "원곡 유사도", range_fit: "음역 적합도", playability: "연주 가능성", voice_leading: "성부 진행",
  role_fit: "역할 적합도", completeness: "음악적 완성도",
};
const ACTION: Record<string, string> = {
  kept: "유지", octave_shifted: "옥타브 이동", moved: "다른 악기로 이동", split: "분할", simplified: "리듬 단순화",
  merged: "병합", dropped: "생략", generated: "생성", revoiced: "재배치", auto_fixed: "자동 수정",
};
const LAYER: Record<string, string> = { melody: "멜로디", bass: "베이스", harmony: "화성", counter: "대선율", fill: "필인" };

const pct = (v: unknown) => (typeof v === "number" ? `${Math.round(v * 100)}%` : "—");

export default function ResultPage() {
  const { project } = useProject();
  const router = useRouter();
  const [job, setJob] = useState<JobDetail | null>(null);
  const [view, setView] = useState<NotesView | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    (async () => {
      const jobs = await api<Job[]>(`/projects/${project.id}/jobs`);
      const ok = jobs.find((j) => j.type === "pipeline" && j.status === "succeeded");
      if (ok) {
        const d = await api<JobDetail>(`/jobs/${ok.id}`);
        setJob(d);
        const rep = d.artifacts.find((a) => a.kind === "analysis_json" && a.filename === "arrangement-report.json");
        if (rep) {
          const res = await fetch(downloadUrl.artifact(rep.id), { credentials: "same-origin", cache: "no-store" });
          if (res.ok) setView(((await res.json()) as { notes_view?: NotesView }).notes_view ?? null);
        }
      }
      setLoaded(true);
    })().catch(setError);
  }, [project.id]);

  async function rerun(plan: Plan | null) {
    if (!job?.arrangement_id) return;
    setBusy(true);
    setError(null);
    try {
      const cur = await api<{ name: string; settings: Record<string, unknown> }>(`/arrangements/${job.arrangement_id}`);
      await api(`/arrangements/${job.arrangement_id}`, { method: "PUT", json: { name: cur.name, settings: { ...cur.settings, plan_override: plan } } });
      const j = await api<JobDetail>(`/arrangements/${job.arrangement_id}/run`, { method: "POST" });
      router.push(`/projects/${project.id}/processing?job=${j.id}`);
    } catch (e) {
      setError(e instanceof ApiError && e.code === "JOB_ACTIVE" ? new Error("이미 처리 중인 작업이 있습니다.") : e);
      setBusy(false);
    }
  }

  if (error && !job) return <ErrorBox error={error} />;
  if (!loaded) return <Spinner />;
  if (!job)
    return (
      <Card>
        <EmptyState icon={<Music2 className="size-6" />} title="아직 결과가 없습니다" desc="처리가 완료되면 이곳에서 악보와 파일을 확인할 수 있습니다."
          action={<Link href={`/projects/${project.id}/settings`} className="text-sm text-accent-400 hover:underline">편곡 설정으로 →</Link>} />
      </Card>
    );

  const r = (job.result ?? {}) as Summary;
  const a = r.arrangement ?? {};
  const isMock = job.execution_mode === "mock";
  const xml = job.artifacts.find((x) => x.kind === "musicxml");
  const sectionLabels = a.plan?.sections.map((s) => s.label) ?? [];
  const counts = r.validation?.counts;
  const errors = counts ? (counts.error ?? 0) : r.validation?.errors;
  const warnings = counts ? (counts.warning ?? 0) : r.validation?.warnings;
  const unresolved = r.validation?.issues?.filter((i) => !i.auto_fixed) ?? [];

  return (
    <div className="space-y-6">
      {isMock && <MockBanner />}
      {!isMock && r.notice && (
        <div role="note" data-testid="arrangement-notice" className="flex gap-3 rounded-lg border border-sky-900/60 bg-sky-950/30 px-4 py-3 text-sm text-sky-200">
          <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
          <div>
            <p>{r.notice}</p>
            {r.quality_verified_by_listening === false && (
              <p className="mt-1 text-xs text-sky-200/70">음악적 품질은 아직 청취 평가로 검증되지 않았습니다. 아래 수치는 원곡 대비 보존율·제약 준수율이며 ‘좋은 편곡’의 보증이 아닙니다.</p>
            )}
          </div>
        </div>
      )}
      {error != null && <ErrorBox error={error} />}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title={<span className="flex items-center gap-2">분석 요약 {isMock && <MockBadge />}</span>}
            sub={isMock ? "아래 값은 고정된 테스트 값이며 업로드한 음원에서 추출한 것이 아닙니다." : "Phase 2 분석 결과(편곡 입력)"}
            action={<JobStatusBadge job={job} />} />
          <dl className="grid grid-cols-2 gap-px bg-ink-800 sm:grid-cols-4">
            {[
              ["템포", r.analysis?.bpm ? `♩ = ${Math.round(r.analysis.bpm * 10) / 10}` : "—"],
              ["박자", r.analysis?.time_signature ?? "—"],
              ["조성", a.transpose_semitones ? `${r.analysis?.key} → ${a.key}` : (r.analysis?.key ?? "—")],
              ["마디 수", a.measures ?? r.analysis?.measures ?? "—"],
            ].map(([k, v]) => (
              <div key={String(k)} className="bg-ink-900 px-5 py-4">
                <dt className="text-xs text-ink-400">{k}</dt>
                <dd className="mt-1 font-mono text-lg">{v}</dd>
              </div>
            ))}
          </dl>
          {r.analysis?.sections && r.analysis.sections.length > 0 && (
            <div className="flex flex-wrap gap-1.5 border-t border-ink-800 px-5 py-3 text-xs">
              <span className="mr-1 text-ink-400">구간</span>
              {r.analysis.sections.map((s, i) => (
                <span key={i} className="rounded border border-ink-700 px-2 py-0.5 font-mono">{s.label} {s.measures.join("–")}</span>
              ))}
            </div>
          )}
          {r.analysis?.chords && (
            <div className="border-t border-ink-800 px-5 py-4">
              <p className="mb-2 text-xs text-ink-400">코드 진행</p>
              <div className="flex flex-wrap gap-1.5">
                {r.analysis.chords.map((c, i) => <span key={i} className="rounded border border-ink-700 bg-ink-950 px-2 py-1 font-mono text-sm">{c}</span>)}
              </div>
            </div>
          )}
        </Card>

        <Card>
          <CardHeader title="편곡 정보" />
          <div className="space-y-2 p-5 text-sm">
            <p><span className="text-ink-400">모드 · </span>{a.mode ? MODE_INFO[a.mode]?.title : "—"}</p>
            {a.mode === "rearrangement" && <p><span className="text-ink-400">스타일 · </span>{a.style ? STYLE_LABELS[a.style] : "—"}</p>}
            {a.plan_source && (
              <p data-testid="plan-source"><span className="text-ink-400">편곡 계획 · </span>{PLAN_SOURCE[a.plan_source] ?? a.plan_source}
                {a.plan_variant && <span className="text-ink-400"> ({VARIANT[a.plan_variant] ?? a.plan_variant})</span>}</p>
            )}
            <p><span className="text-ink-400">검증 · </span>{errors != null ? `오류 ${errors} · 경고 ${warnings ?? 0}` : "—"}
              {r.validation?.auto_fixes ? <span className="text-ink-400"> (자동 수정 {r.validation.auto_fixes})</span> : null}
              {counts?.info ? <span className="text-ink-400"> · 참고 {counts.info}</span> : null}
              {r.validation?.note && <span className="block text-xs text-amber-300/80">{r.validation.note}</span>}</p>
            {a.plan_override_ignored && <p className="text-xs text-amber-300">{a.plan_override_ignored}</p>}
            <ul className="space-y-1 border-t border-ink-800 pt-3">
              {a.parts?.map((p, i) => (
                <li key={i} className="flex justify-between gap-2">
                  <span>{p.label}</span>
                  <span className="text-right text-ink-400">
                    {p.roles_by_section
                      ? [...new Set(p.roles_by_section)].map((x) => PLAN_ROLE_LABELS[x] ?? x).join(" · ")
                      : p.role ? (ROLE_LABELS[p.role] ?? p.role) : ""}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </Card>
      </div>

      {r.fidelity && r.objective && (
        <div className="grid gap-6 lg:grid-cols-3">
          <Card>
            <CardHeader title="원곡과 비교" sub="원곡(분석 IR) 대비 보존율" />
            <dl className="space-y-1.5 p-5 text-sm" data-testid="fidelity">
              {[
                ["멜로디 음 보존", r.fidelity.melody_pitch_preservation],
                ["멜로디 윤곽", r.fidelity.melody_contour_similarity],
                ["화성 보존", r.fidelity.harmony_preservation],
                ["리듬 유사도", r.fidelity.rhythm_similarity],
                ["원음 유지율", r.fidelity.note_retention],
              ].map(([k, v]) => <div key={String(k)} className="flex justify-between"><dt className="text-ink-400">{String(k)}</dt><dd className="font-mono">{pct(v)}</dd></div>)}
            </dl>
          </Card>
          <Card>
            <CardHeader title="사용자 조건 준수" />
            <dl className="space-y-1.5 p-5 text-sm">
              {[
                ["음역 이내", pct(r.compliance?.range_absolute)],
                ["편한 음역", pct(r.compliance?.range_comfortable)],
                ["난이도 최소 음가", pct(r.compliance?.min_note_value)],
                ["미해결 오류", r.compliance?.unresolved_errors ?? "—"],
                ["역할 고정", r.compliance?.role_locks_honoured ?? "—"],
                ["쉼 지정 위반", r.compliance?.rest_constraint_violations ?? "—"],
              ].map(([k, v]) => <div key={String(k)} className="flex justify-between"><dt className="text-ink-400">{String(k)}</dt><dd className="font-mono">{String(v)}</dd></div>)}
            </dl>
          </Card>
          <Card>
            <CardHeader title="최적화 점수" sub={`후보 ${r.objective.candidates.length}개 중 최고점 선택`} />
            <div className="space-y-1.5 p-5 text-sm">
              {Object.entries(r.objective.terms).map(([k, v]) => (
                <div key={k} className="flex items-center gap-2">
                  <span className="w-24 text-ink-400">{TERM[k] ?? k}</span>
                  <div className="h-1.5 flex-1 rounded bg-ink-800"><div className="h-1.5 rounded bg-accent-400" style={{ width: `${v * 100}%` }} /></div>
                  <span className="w-14 text-right font-mono text-xs">{v.toFixed(2)} <span className="text-ink-500">×{r.objective!.weights[k]?.toFixed(2)}</span></span>
                </div>
              ))}
              <p className="border-t border-ink-800 pt-2 text-xs text-ink-400">
                {r.objective.candidates.map((c) => `${VARIANT[c.variant] ?? c.variant} ${c.objective.toFixed(3)}`).join(" · ")}
              </p>
            </div>
          </Card>
        </div>
      )}

      {view && (
        <Card>
          <CardHeader title="원곡 ↔ 편곡 비교" sub="피아노 롤 (음 위에 마우스를 올리면 파트·출처 표시)" />
          <div className="p-5"><PianoRoll view={view} /></div>
        </Card>
      )}

      {(a.rationale?.length || r.changes_summary) && (
        <div className="grid gap-6 lg:grid-cols-2">
          {a.rationale && a.rationale.length > 0 && (
            <Card>
              <CardHeader title="편곡 결정 근거" sub="규칙 기반 전략이 기록한 이유" />
              <ul className="list-disc space-y-1 py-4 pl-9 pr-5 text-sm text-ink-300">
                {a.rationale.map((x, i) => <li key={i}>{x}</li>)}
                {a.constraints_applied?.map((x, i) => <li key={`c${i}`} className="text-ink-400">제약: {x}</li>)}
              </ul>
            </Card>
          )}
          {r.changes_summary && (
            <Card>
              <CardHeader title="변경 이력 요약" sub="원곡의 모든 음에 대해 처리 결과를 기록 (전체 목록은 리포트 JSON)" />
              <div className="space-y-2 p-5 text-sm" data-testid="changes-summary">
                {Object.entries(r.changes_summary).map(([layer, acts]) => (
                  <div key={layer} className="flex flex-wrap items-baseline gap-1.5">
                    <span className="w-14 text-ink-400">{LAYER[layer] ?? layer}</span>
                    {Object.entries(acts).map(([k, v]) => (
                      <span key={k} className={`rounded px-1.5 py-0.5 text-xs ${k === "dropped" ? "bg-rose-950/60 text-rose-200" : "bg-ink-850"}`}>{ACTION[k] ?? k} {v}</span>
                    ))}
                  </div>
                ))}
                {unresolved.length > 0 && (
                  <ul className="mt-2 space-y-0.5 border-t border-ink-800 pt-2 text-xs text-ink-400">
                    {unresolved.slice(0, 8).map((i, k) => <li key={k}>[{i.severity}] {i.part ?? ""} {i.measure ? `m.${i.measure}` : ""} {i.message}</li>)}
                  </ul>
                )}
              </div>
            </Card>
          )}
        </div>
      )}

      {a.plan && a.parts && job.arrangement_id && (
        <Card>
          <CardHeader title="역할 배분 수정" sub={`구간(${sectionLabels.join(" · ")}) × 파트별 역할을 바꿔 다시 편곡합니다.`} />
          <div className="p-5">
            <PlanEditor plan={a.plan} parts={a.parts} busy={busy} edited={a.plan_source === "rules+user"}
              onRun={(p) => void rerun(p)} onReset={() => void rerun(null)} />
          </div>
        </Card>
      )}

      {xml && (
        <Card>
          <CardHeader title={<span className="flex items-center gap-2">총보 미리보기 {isMock && <MockBadge />}</span>} sub="웹 악보 편집·재생은 Phase 8에서 제공됩니다." />
          <div className="p-4"><ScorePreview url={downloadUrl.artifact(xml.id)} /></div>
        </Card>
      )}

      <Card>
        <CardHeader title="결과 파일" sub={`생성 ${formatDate(job.finished_at ?? job.created_at)}`}
          action={<Link href={`/projects/${project.id}/settings`} className="inline-flex items-center gap-1 text-xs text-accent-400 hover:underline"><RefreshCw className="size-3" /> 설정 바꿔 다시 만들기</Link>} />
        <ul className="divide-y divide-ink-800">
          {job.artifacts.map((x) => <ArtifactRow key={x.id} a={x} />)}
        </ul>
        <p className="border-t border-ink-800 px-5 py-3 text-xs text-ink-400">PDF 악보와 미리듣기 음원 렌더링은 Phase 7에서 추가됩니다.</p>
      </Card>
    </div>
  );
}

function ArtifactRow({ a }: { a: ArtifactInfo }) {
  const k = KIND[a.kind] ?? { label: a.kind, icon: FileMusic, desc: "" };
  const Icon = k.icon;
  return (
    <li className="flex items-center gap-4 px-5 py-3">
      <Icon className="size-5 text-accent-400" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="flex items-center gap-2 text-sm font-medium">{k.label} {a.execution_mode === "mock" && <MockBadge />}</p>
        <p className="truncate text-xs text-ink-400">{a.filename} · {formatBytes(a.size_bytes)}{k.desc && ` · ${k.desc}`}</p>
      </div>
      <a href={downloadUrl.artifact(a.id)} download className="inline-flex h-8 items-center gap-1.5 rounded-md border border-ink-700 px-3 text-sm hover:bg-ink-800" data-testid={`download-${a.kind}`}>
        <Download className="size-4" /> 다운로드
      </a>
    </li>
  );
}
