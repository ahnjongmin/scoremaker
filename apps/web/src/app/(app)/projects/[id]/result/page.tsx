"use client";

import { Download, FileCode2, FileJson, FileMusic, Music2, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { MockBadge, MockBanner } from "@/components/MockNotice";
import { useProject } from "@/components/project";
import { ScorePreview } from "@/components/ScorePreview";
import { JobStatusBadge } from "@/components/status";
import { Card, CardHeader, EmptyState, ErrorBox, Spinner } from "@/components/ui";
import { api, downloadUrl } from "@/lib/api";
import { formatBytes, formatDate, MODE_INFO, ROLE_LABELS, STYLE_LABELS } from "@/lib/music";
import type { ArtifactInfo, Job, JobDetail, Role } from "@/lib/types";

const KIND = {
  musicxml: { label: "MusicXML 총보", icon: FileCode2, desc: "MuseScore · Sibelius · Finale 등에서 열기" },
  midi: { label: "MIDI", icon: FileMusic, desc: "DAW · 연습용 재생" },
  analysis_json: { label: "분석 요약 (JSON)", icon: FileJson, desc: "분석·편곡 메타데이터" },
  pdf: { label: "PDF 악보", icon: FileMusic, desc: "" },
  audio: { label: "미리듣기 음원", icon: Music2, desc: "" },
} as Record<string, { label: string; icon: typeof FileMusic; desc: string }>;

interface Summary {
  is_test_data?: boolean;
  notice?: string;
  analysis?: { bpm?: number; time_signature?: string; key?: string; chords?: string[]; sections?: { label: string; measures: number[] }[] };
  arrangement?: { mode?: keyof typeof MODE_INFO; style?: string; parts?: { label: string; instrument_id: string; role: Role }[]; measures?: number };
  validation?: { errors: number; warnings: number; note?: string };
}

export default function ResultPage() {
  const { project } = useProject();
  const [job, setJob] = useState<JobDetail | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    (async () => {
      const jobs = await api<Job[]>(`/projects/${project.id}/jobs`);
      const ok = jobs.find((j) => j.status === "succeeded");
      if (ok) setJob(await api<JobDetail>(`/jobs/${ok.id}`));
      setLoaded(true);
    })().catch(setError);
  }, [project.id]);

  if (error) return <ErrorBox error={error} />;
  if (!loaded) return <Spinner />;
  if (!job)
    return (
      <Card>
        <EmptyState icon={<Music2 className="size-6" />} title="아직 결과가 없습니다" desc="처리가 완료되면 이곳에서 악보와 파일을 확인할 수 있습니다."
          action={<Link href={`/projects/${project.id}/settings`} className="text-sm text-accent-400 hover:underline">편곡 설정으로 →</Link>} />
      </Card>
    );

  const r = (job.result ?? {}) as Summary;
  const isMock = job.execution_mode === "mock";
  const xml = job.artifacts.find((a) => a.kind === "musicxml");

  return (
    <div className="space-y-6">
      {isMock && <MockBanner />}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title={<span className="flex items-center gap-2">분석 요약 {isMock && <MockBadge />}</span>}
            sub={isMock ? "아래 값은 고정된 테스트 값이며 업로드한 음원에서 추출한 것이 아닙니다." : undefined}
            action={<JobStatusBadge job={job} />} />
          <dl className="grid grid-cols-2 gap-px bg-ink-800 sm:grid-cols-4">
            {[
              ["템포", r.analysis?.bpm ? `♩ = ${r.analysis.bpm}` : "—"],
              ["박자", r.analysis?.time_signature ?? "—"],
              ["조성", r.analysis?.key ?? "—"],
              ["마디 수", r.arrangement?.measures ?? "—"],
            ].map(([k, v]) => (
              <div key={String(k)} className="bg-ink-900 px-5 py-4">
                <dt className="text-xs text-ink-400">{k}</dt>
                <dd className="mt-1 font-mono text-lg">{v}</dd>
              </div>
            ))}
          </dl>
          {r.analysis?.chords && (
            <div className="border-t border-ink-800 px-5 py-4">
              <p className="mb-2 text-xs text-ink-400">코드 진행</p>
              <div className="flex flex-wrap gap-1.5">
                {r.analysis.chords.map((c, i) => (
                  <span key={i} className="rounded border border-ink-700 bg-ink-950 px-2 py-1 font-mono text-sm">{c}</span>
                ))}
              </div>
            </div>
          )}
        </Card>

        <Card>
          <CardHeader title="편곡 정보" />
          <div className="space-y-3 p-5 text-sm">
            <p><span className="text-ink-400">모드 · </span>{r.arrangement?.mode ? MODE_INFO[r.arrangement.mode]?.title : "—"}</p>
            <p><span className="text-ink-400">스타일 · </span>{r.arrangement?.style ? STYLE_LABELS[r.arrangement.style] : "—"}</p>
            <p><span className="text-ink-400">검증 · </span>{r.validation ? `오류 ${r.validation.errors} · 경고 ${r.validation.warnings}` : "—"}
              {r.validation?.note && <span className="block text-xs text-amber-300/80">{r.validation.note}</span>}</p>
            <ul className="space-y-1 border-t border-ink-800 pt-3">
              {r.arrangement?.parts?.map((p, i) => (
                <li key={i} className="flex justify-between gap-2"><span>{p.label}</span><span className="text-ink-400">{ROLE_LABELS[p.role] ?? p.role}</span></li>
              ))}
            </ul>
          </div>
        </Card>
      </div>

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
          {job.artifacts.map((a) => <ArtifactRow key={a.id} a={a} />)}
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
