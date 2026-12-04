"use client";

import { ArrowRight, CheckCircle2, FolderOpen, Loader, Music2, Plus } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { PageHeader } from "@/components/AppShell";
import { useAuth } from "@/components/auth";
import { nextStepHref, projectStage } from "@/components/status";
import { Badge, Card, CardHeader, EmptyState, ErrorBox, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/music";
import type { ProjectList } from "@/lib/types";

export default function DashboardPage() {
  const { user } = useAuth();
  const [data, setData] = useState<ProjectList | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    api<ProjectList>("/projects?limit=100").then(setData).catch(setError);
  }, []);

  const items = data?.items ?? [];
  const done = items.filter((p) => p.progress.latest_job_status === "succeeded").length;
  const active = items.filter((p) => ["queued", "running"].includes(p.progress.latest_job_status ?? "")).length;

  return (
    <>
      <PageHeader
        title={`안녕하세요, ${user?.display_name ?? ""}님`}
        sub="오늘은 어떤 곡을 편곡해 볼까요?"
        actions={
          <Link href="/projects/new" className="inline-flex h-10 items-center gap-2 rounded-md bg-accent-400 px-4 text-sm font-medium text-ink-950 hover:bg-accent-300">
            <Plus className="size-4" /> 새 프로젝트
          </Link>
        }
      />
      <ErrorBox error={error} className="mb-4" />
      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        {[
          { label: "전체 프로젝트", value: data?.total, icon: FolderOpen },
          { label: "처리 중", value: active, icon: Loader },
          { label: "결과 생성 완료", value: done, icon: CheckCircle2 },
        ].map(({ label, value, icon: Icon }) => (
          <Card key={label} className="flex items-center gap-4 p-5">
            <div className="rounded-lg bg-ink-800 p-2.5 text-accent-400"><Icon className="size-5" aria-hidden /></div>
            <div>
              <p className="text-xs text-ink-400">{label}</p>
              <p className="text-2xl font-semibold tabular-nums">{data ? value : "–"}</p>
            </div>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader
          title="최근 프로젝트"
          action={<Link href="/projects" className="text-xs text-accent-400 hover:underline">전체 보기</Link>}
        />
        {!data && !error ? (
          <div className="px-5"><Spinner /></div>
        ) : items.length === 0 ? (
          <EmptyState
            icon={<Music2 className="size-6" />}
            title="아직 프로젝트가 없습니다"
            desc="음원을 업로드하고 편성을 고르면 편곡을 시작할 수 있어요."
            action={<Link href="/projects/new" className="text-sm text-accent-400 hover:underline">첫 프로젝트 만들기 →</Link>}
          />
        ) : (
          <ul className="divide-y divide-ink-800">
            {items.slice(0, 6).map((p) => {
              const stage = projectStage(p);
              return (
                <li key={p.id}>
                  <Link href={nextStepHref(p)} className="flex items-center gap-4 px-5 py-4 hover:bg-ink-850">
                    <div className="grid size-10 shrink-0 place-items-center rounded-md bg-ink-800 text-ink-300"><Music2 className="size-5" /></div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium">{p.title}</p>
                      <p className="truncate text-xs text-ink-400">
                        {p.source?.original_filename ?? "파일 없음"} · 악기 {p.ensemble_size}개 · {formatDate(p.updated_at)}
                      </p>
                    </div>
                    <Badge tone={stage.tone}>{stage.label}</Badge>
                    <ArrowRight className="size-4 text-ink-600" aria-hidden />
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </Card>
    </>
  );
}
