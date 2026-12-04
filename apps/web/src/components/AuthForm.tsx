"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Logo } from "./AppShell";
import { Button, ErrorBox, Field, Input } from "./ui";
import { api, ApiError } from "@/lib/api";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const next = params.get("next");
  const dest = next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard";

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (mode === "register") {
        await api("/auth/register", { method: "POST", json: { email, password, display_name: name, locale: "ko" } });
      } else {
        await api("/auth/login", { method: "POST", json: { email, password } });
      }
      router.replace(dest);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(
          err.code === "INVALID_CREDENTIALS"
            ? "이메일 또는 비밀번호가 올바르지 않습니다."
            : err.code === "EMAIL_TAKEN"
              ? "이미 가입된 이메일입니다."
              : err.code === "VALIDATION_ERROR"
                ? "입력값을 확인해 주세요. 비밀번호는 8자 이상이어야 합니다."
                : err.detail,
        );
      } else setError("서버에 연결할 수 없습니다.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen place-items-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex justify-center"><Logo /></div>
        <form onSubmit={submit} className="space-y-4 rounded-xl border border-ink-800 bg-ink-900 p-6">
          <h1 className="text-lg font-semibold">{mode === "login" ? "로그인" : "계정 만들기"}</h1>
          {mode === "register" && (
            <Field label="이름" htmlFor="name">
              <Input id="name" required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" />
            </Field>
          )}
          <Field label="이메일" htmlFor="email">
            <Input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
          </Field>
          <Field label="비밀번호" htmlFor="password" hint={mode === "register" ? "8자 이상" : undefined}>
            <Input
              id="password"
              type="password"
              required
              minLength={mode === "register" ? 8 : 1}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
            />
          </Field>
          <ErrorBox error={error} />
          <Button type="submit" className="w-full" loading={busy}>
            {mode === "login" ? "로그인" : "가입하고 시작하기"}
          </Button>
          <p className="text-center text-sm text-ink-400">
            {mode === "login" ? (
              <>계정이 없나요? <Link className="text-accent-400 hover:underline" href="/register">회원가입</Link></>
            ) : (
              <>이미 계정이 있나요? <Link className="text-accent-400 hover:underline" href="/login">로그인</Link></>
            )}
          </p>
        </form>
      </div>
    </div>
  );
}
