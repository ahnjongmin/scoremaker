"use client";

import clsx from "clsx";
import { AudioWaveform, FolderClock, LayoutDashboard, LogOut, Menu, Plus, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { useAuth } from "./auth";
import { MockBadge } from "./MockNotice";
import { Spinner } from "./ui";
import { api } from "@/lib/api";

const NAV = [
  { href: "/dashboard", label: "대시보드", icon: LayoutDashboard },
  { href: "/projects/new", label: "새 프로젝트", icon: Plus },
  { href: "/projects", label: "프로젝트 기록", icon: FolderClock },
];

export function Logo() {
  return (
    <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight text-ink-100">
      <span className="grid size-8 place-items-center rounded-md bg-accent-400 text-ink-950">
        <AudioWaveform className="size-5" aria-hidden />
      </span>
      <span>
        AI Orchestrator
        <span className="ml-1.5 align-middle text-[10px] font-medium tracking-widest text-ink-400">BETA</span>
      </span>
    </Link>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [pipeline, setPipeline] = useState<string | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [loading, user, router, pathname]);

  useEffect(() => {
    api<{ pipeline_profile: string }>("/health")
      .then((h) => setPipeline(h.pipeline_profile))
      .catch(() => setPipeline(null));
  }, []);

  useEffect(() => setOpen(false), [pathname]);

  if (loading || !user) return <div className="grid min-h-screen place-items-center"><Spinner /></div>;

  const active = (href: string) =>
    href === "/projects" ? pathname === "/projects" || (pathname.startsWith("/projects/") && pathname !== "/projects/new") : pathname === href;

  const nav = (
    <nav className="flex flex-1 flex-col gap-1 p-3" aria-label="주 메뉴">
      {NAV.map(({ href, label, icon: Icon }) => (
        <Link
          key={href}
          href={href}
          className={clsx(
            "flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
            active(href) ? "bg-ink-800 text-ink-100" : "text-ink-400 hover:bg-ink-850 hover:text-ink-100",
          )}
        >
          <Icon className="size-4" aria-hidden /> {label}
        </Link>
      ))}
      <div className="mt-auto space-y-3 border-t border-ink-800 pt-3">
        {pipeline === "mock" && (
          <div className="rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-xs text-amber-200/90">
            <div className="mb-1"><MockBadge /></div>
            개발 모드: 분석 결과가 없는 프로젝트의 편곡은 테스트 파이프라인(MOCK)으로 만들어집니다. 분석을 먼저 실행하면 실제 편곡 엔진(규칙 기반)이 사용됩니다.
          </div>
        )}
        <div className="flex items-center justify-between gap-2 px-1">
          <div className="min-w-0">
            <p className="truncate text-sm font-medium">{user.display_name}</p>
            <p className="truncate text-xs text-ink-400">{user.email}</p>
          </div>
          <button onClick={() => void logout()} className="rounded p-2 text-ink-400 hover:bg-ink-800 hover:text-ink-100" aria-label="로그아웃" title="로그아웃">
            <LogOut className="size-4" />
          </button>
        </div>
      </div>
    </nav>
  );

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-ink-800 bg-ink-900 lg:flex">
        <div className="flex h-16 items-center border-b border-ink-800 px-4"><Logo /></div>
        {nav}
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-black/60" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 flex w-64 flex-col border-r border-ink-800 bg-ink-900">
            <div className="flex h-16 items-center justify-between border-b border-ink-800 px-4">
              <Logo />
              <button onClick={() => setOpen(false)} aria-label="메뉴 닫기" className="p-2 text-ink-400"><X className="size-5" /></button>
            </div>
            {nav}
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center gap-3 border-b border-ink-800 bg-ink-900 px-4 lg:hidden">
          <button onClick={() => setOpen(true)} aria-label="메뉴 열기" className="p-1.5 text-ink-300"><Menu className="size-5" /></button>
          <Logo />
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">{children}</main>
      </div>
    </div>
  );
}

export function PageHeader({ title, sub, actions }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {sub && <p className="mt-1 text-sm text-ink-400">{sub}</p>}
      </div>
      {actions && <div className="flex gap-2">{actions}</div>}
    </div>
  );
}
