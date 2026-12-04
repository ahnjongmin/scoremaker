"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { PageHeader } from "@/components/AppShell";
import { Button, Card, ErrorBox, Field, Input } from "@/components/ui";
import { api } from "@/lib/api";
import type { Project } from "@/lib/types";

export default function NewProjectPage() {
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const p = await api<Project>("/projects", { method: "POST", json: { title, description: description || null } });
      router.push(`/projects/${p.id}/upload`);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-2xl">
      <PageHeader title="새 프로젝트" sub="편곡할 곡의 이름을 정하고 다음 단계에서 음원을 업로드합니다." />
      <Card className="p-6">
        <form onSubmit={submit} className="space-y-5">
          <Field label="곡 / 프로젝트 이름" htmlFor="title">
            <Input id="title" required maxLength={200} autoFocus placeholder="예: 봄날 — 현악 4중주 버전" value={title} onChange={(e) => setTitle(e.target.value)} />
          </Field>
          <Field label="메모 (선택)" htmlFor="desc" hint="연주 행사, 단원 구성 등 기억할 내용을 적어두세요.">
            <textarea
              id="desc"
              rows={4}
              maxLength={2000}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full rounded-md border border-ink-700 bg-ink-950 px-3 py-2 text-sm focus:border-accent-400 focus:ring-1 focus:ring-accent-400 focus:outline-none"
            />
          </Field>
          <ErrorBox error={error} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => router.back()}>취소</Button>
            <Button type="submit" loading={busy}>만들고 음원 업로드하기</Button>
          </div>
        </form>
      </Card>
    </div>
  );
}
