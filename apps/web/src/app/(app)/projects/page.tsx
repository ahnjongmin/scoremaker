"use client";

import { FolderClock, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { PageHeader } from "@/components/AppShell";
import { MockBadge } from "@/components/MockNotice";
import { nextStepHref, projectStage } from "@/components/status";
import { Badge, Button, Card, EmptyState, ErrorBox, Input, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate, formatDuration } from "@/lib/music";
import type { Project, ProjectList } from "@/lib/types";

export default function ProjectHistoryPage() {
  const [q, setQ] = useState("");
  const [data, setData] = useState<ProjectList | null>(null);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async (query: string) => {
    try {
      setData(await api<ProjectList>(`/projects?limit=100${query ? `&q=${encodeURIComponent(query)}` : ""}`));
    } catch (e) {
      setError(e);
    }
  }, []);

  useEffect(() => {
    const t = setTimeout(() => void load(q), 250);
    return () => clearTimeout(t);
  }, [q, load]);

  async function remove(p: Project) {
    if (!confirm(`'${p.title}' 프로젝트와 업로드한 파일, 결과물을 모두 삭제할까요? 되돌릴 수 없습니다.`)) return;
    try {
      await api(`/projects/${p.id}`, { method: "DELETE" });
      await load(q);
    } catch (e) {
      setError(e);
    }
  }

  return (
    <>
      <PageHeader title="프로젝트 기록" sub="만든 프로젝트와 처리 결과를 확인합니다." />
      <div className="mb-4 relative max-w-sm">
        <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-ink-600" />
        <Input aria-label="프로젝트 검색" placeholder="제목 또는 메모 검색" className="pl-9" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <ErrorBox error={error} className="mb-4" />
      <Card>
        {!data ? (
          <div className="px-5"><Spinner /></div>
        ) : data.items.length === 0 ? (
          <EmptyState icon={<FolderClock className="size-6" />} title={q ? "검색 결과가 없습니다" : "프로젝트가 없습니다"}
            action={<Link href="/projects/new" className="text-sm text-accent-400 hover:underline">새 프로젝트 만들기 →</Link>} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-ink-800 text-left text-xs text-ink-400">
                <tr>
                  <th className="px-5 py-3 font-medium">프로젝트</th>
                  <th className="hidden px-3 py-3 font-medium md:table-cell">원본 파일</th>
                  <th className="hidden px-3 py-3 font-medium sm:table-cell">편성</th>
                  <th className="px-3 py-3 font-medium">상태</th>
                  <th className="hidden px-3 py-3 font-medium lg:table-cell">수정일</th>
                  <th className="px-3 py-3"><span className="sr-only">작업</span></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-800">
                {data.items.map((p) => {
                  const stage = projectStage(p);
                  return (
                    <tr key={p.id} className="hover:bg-ink-850">
                      <td className="px-5 py-3">
                        <Link href={nextStepHref(p)} className="font-medium hover:text-accent-400">{p.title}</Link>
                        {p.description && <p className="max-w-xs truncate text-xs text-ink-400">{p.description}</p>}
                      </td>
                      <td className="hidden px-3 py-3 text-ink-300 md:table-cell">
                        {p.source ? (
                          <span className="block max-w-[14rem] truncate">
                            {p.source.original_filename} <span className="text-ink-400">· {formatDuration(p.source.duration_s)}</span>
                          </span>
                        ) : <span className="text-ink-600">—</span>}
                      </td>
                      <td className="hidden px-3 py-3 text-ink-300 tabular-nums sm:table-cell">{p.ensemble_size ? `${p.ensemble_size}개 악기` : "—"}</td>
                      <td className="px-3 py-3">
                        <span className="inline-flex items-center gap-1.5">
                          <Badge tone={stage.tone}>{stage.label}</Badge>
                          {p.latest_job?.execution_mode === "mock" && <MockBadge />}
                        </span>
                      </td>
                      <td className="hidden px-3 py-3 text-ink-400 lg:table-cell">{formatDate(p.updated_at)}</td>
                      <td className="px-3 py-3 text-right">
                        <Button variant="ghost" size="sm" aria-label={`${p.title} 삭제`} onClick={() => void remove(p)}>
                          <Trash2 className="size-4" />
                        </Button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
