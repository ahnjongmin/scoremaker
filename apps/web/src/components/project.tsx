"use client";

import clsx from "clsx";
import { Check } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { ErrorBox, Spinner } from "./ui";
import { api } from "@/lib/api";
import type { Project } from "@/lib/types";

interface ProjectCtx {
  project: Project;
  reload: () => Promise<Project>;
}
const Ctx = createContext<ProjectCtx | null>(null);

export function useProject(): ProjectCtx {
  const v = useContext(Ctx);
  if (!v) throw new Error("useProject outside ProjectProvider");
  return v;
}

export function ProjectProvider({ id, children }: { id: string; children: ReactNode }) {
  const [project, setProject] = useState<Project | null>(null);
  const [error, setError] = useState<unknown>(null);
  const reload = useCallback(async () => {
    const p = await api<Project>(`/projects/${id}`);
    setProject(p);
    return p;
  }, [id]);
  useEffect(() => {
    reload().catch(setError);
  }, [reload]);
  if (error) return <ErrorBox error={error} />;
  if (!project) return <Spinner />;
  return <Ctx.Provider value={{ project, reload }}>{children}</Ctx.Provider>;
}

const STEPS = [
  { slug: "upload", label: "음원 업로드" },
  { slug: "analysis", label: "음악 분석" },
  { slug: "instruments", label: "악기 구성" },
  { slug: "settings", label: "편곡 설정" },
  { slug: "processing", label: "처리 상태" },
  { slug: "result", label: "결과" },
] as const;

export function ProjectStepper() {
  const { project } = useProject();
  const pathname = usePathname();
  const s = project.progress;
  const done: Record<string, boolean> = {
    upload: s.has_source,
    analysis: Boolean(s.has_analysis),
    instruments: s.has_ensemble,
    settings: s.has_settings,
    processing: s.latest_job_status === "succeeded",
    result: s.latest_job_status === "succeeded",
  };
  return (
    <nav aria-label="프로젝트 단계" className="mb-6 overflow-x-auto">
      <ol className="flex min-w-max items-center gap-1 rounded-lg border border-ink-800 bg-ink-900 p-1">
        {STEPS.map((st, i) => {
          const current = pathname.endsWith(`/${st.slug}`);
          return (
            <li key={st.slug} className="flex items-center">
              <Link
                href={`/projects/${project.id}/${st.slug}`}
                aria-current={current ? "step" : undefined}
                className={clsx(
                  "flex items-center gap-2 rounded-md px-3 py-2 text-sm transition-colors",
                  current ? "bg-ink-800 text-ink-100" : "text-ink-400 hover:text-ink-100",
                )}
              >
                <span
                  className={clsx(
                    "grid size-5 place-items-center rounded-full text-[11px] font-semibold",
                    done[st.slug] ? "bg-emerald-500/20 text-emerald-300" : current ? "bg-accent-400 text-ink-950" : "bg-ink-700 text-ink-300",
                  )}
                >
                  {done[st.slug] ? <Check className="size-3" /> : i + 1}
                </span>
                {st.label}
              </Link>
              {i < STEPS.length - 1 && <span className="mx-1 h-px w-4 bg-ink-700" aria-hidden />}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

export function ProjectTitle() {
  const { project } = useProject();
  return (
    <div className="mb-4">
      <Link href="/projects" className="text-xs text-ink-400 hover:text-ink-100">← 프로젝트 기록</Link>
      <h1 className="mt-1 text-2xl font-semibold tracking-tight">{project.title}</h1>
      {project.description && <p className="mt-1 text-sm text-ink-400">{project.description}</p>}
    </div>
  );
}
