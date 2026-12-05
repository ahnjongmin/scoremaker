"use client";

import clsx from "clsx";
import { ArrowRight, FileAudio, FileMusic, UploadCloud, X } from "lucide-react";
import Link from "next/link";
import { useRef, useState, type DragEvent } from "react";
import { useProject } from "@/components/project";
import { Badge, Button, Card, CardHeader, ErrorBox, ProgressBar } from "@/components/ui";
import { ApiError, downloadUrl, uploadWithProgress } from "@/lib/api";
import { formatBytes, formatDate, formatDuration } from "@/lib/music";
import type { Asset } from "@/lib/types";

const ACCEPT = ".mp3,.wav,.flac,.mid,.midi,.musicxml,.xml,.mxl";
const MAX_MB = 50;
const EXT_OK = /\.(mp3|wav|flac|midi?|musicxml|xml|mxl)$/i;

const ERRORS: Record<string, string> = {
  FILE_TOO_LARGE: `파일이 너무 큽니다 (최대 ${MAX_MB}MB).`,
  DURATION_TOO_LONG: "곡이 너무 깁니다 (최대 8분).",
  DURATION_TOO_SHORT: "1초보다 짧은 파일은 처리할 수 없습니다.",
  UNSUPPORTED_FORMAT: "지원하지 않는 형식이거나 파일 내용이 확장자와 다릅니다.",
  CORRUPT_FILE: "파일을 읽을 수 없습니다. 손상되었거나 올바른 형식이 아닙니다.",
  RIGHTS_NOT_ATTESTED: "권리 확인에 동의해 주세요.",
  JOB_ACTIVE: "처리 중인 작업이 있어 지금은 업로드할 수 없습니다.",
};

export default function UploadPage() {
  const { project, reload } = useProject();
  const [file, setFile] = useState<File | null>(null);
  const [rights, setRights] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [drag, setDrag] = useState(false);
  const abort = useRef<AbortController | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const current = project.source;

  function pick(f: File | undefined) {
    setError(null);
    if (!f) return;
    if (!EXT_OK.test(f.name)) return setError(ERRORS.UNSUPPORTED_FORMAT!);
    if (f.size > MAX_MB * 1024 * 1024) return setError(ERRORS.FILE_TOO_LARGE!);
    setFile(f);
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDrag(false);
    pick(e.dataTransfer.files[0]);
  }

  async function start() {
    if (!file) return;
    setError(null);
    setProgress(0);
    abort.current = new AbortController();
    const form = new FormData();
    form.append("file", file);
    form.append("rights_attested", String(rights));
    try {
      await uploadWithProgress<Asset>(`/projects/${project.id}/assets`, form, setProgress, abort.current.signal);
      setFile(null);
      await reload();
    } catch (e) {
      if (e instanceof ApiError && e.code !== "ABORTED") setError(ERRORS[e.code] ?? e.detail);
    } finally {
      setProgress(null);
    }
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
      <div className="space-y-6">
        <Card>
          <CardHeader title="음원 또는 악보 파일 업로드" sub="MP3 · WAV · FLAC 음원, 또는 MIDI · MusicXML 악보 파일 (최대 50MB, 8분)" />
          <div className="p-5">
            <div
              onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
              onDragLeave={() => setDrag(false)}
              onDrop={onDrop}
              onClick={() => inputRef.current?.click()}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && inputRef.current?.click()}
              role="button"
              tabIndex={0}
              aria-label="파일 선택 또는 끌어다 놓기"
              className={clsx(
                "flex cursor-pointer flex-col items-center justify-center gap-3 rounded-lg border-2 border-dashed px-6 py-12 text-center transition-colors",
                drag ? "border-accent-400 bg-accent-400/5" : "border-ink-700 hover:border-ink-600 hover:bg-ink-850",
              )}
            >
              <UploadCloud className="size-10 text-ink-400" aria-hidden />
              <div>
                <p className="font-medium">파일을 끌어다 놓거나 클릭해서 선택하세요</p>
                <p className="mt-1 text-xs text-ink-400">팝·보컬곡과 합주곡 음원을 우선 지원합니다. MIDI/MusicXML은 채보 오류 없이 가장 정확합니다.</p>
              </div>
              <input ref={inputRef} type="file" accept={ACCEPT} className="hidden" data-testid="file-input" onChange={(e) => pick(e.target.files?.[0])} />
            </div>

            {file && (
              <div className="mt-4 space-y-4 rounded-lg border border-ink-800 bg-ink-950 p-4">
                <div className="flex items-center gap-3">
                  <FileAudio className="size-5 text-accent-400" aria-hidden />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{file.name}</p>
                    <p className="text-xs text-ink-400">{formatBytes(file.size)}</p>
                  </div>
                  {progress === null && (
                    <button onClick={() => setFile(null)} aria-label="선택 취소" className="p-1 text-ink-400 hover:text-ink-100"><X className="size-4" /></button>
                  )}
                </div>
                <label className="flex items-start gap-2 text-sm text-ink-300">
                  <input type="checkbox" className="mt-0.5 size-4 accent-[var(--color-accent-400)]" checked={rights} onChange={(e) => setRights(e.target.checked)} />
                  <span>이 파일을 사용할 권리가 있거나, 개인 연습·비공개 연주 목적으로만 사용합니다. 결과물의 공개 배포는 원곡 저작권자의 허락이 필요할 수 있습니다.</span>
                </label>
                {progress !== null ? (
                  <div className="space-y-2">
                    <ProgressBar value={progress * 100} />
                    <div className="flex items-center justify-between text-xs text-ink-400">
                      <span>{progress < 1 ? `업로드 중… ${Math.round(progress * 100)}%` : "서버에서 파일 검증 중…"}</span>
                      {progress < 1 && <button className="text-ink-300 hover:text-ink-100" onClick={() => abort.current?.abort()}>취소</button>}
                    </div>
                  </div>
                ) : (
                  <Button onClick={() => void start()} disabled={!rights} className="w-full">업로드</Button>
                )}
              </div>
            )}
            <ErrorBox error={error} className="mt-4" />
          </div>
        </Card>

        {project.source && (
          <Card>
            <CardHeader title="현재 원본 파일" action={<Badge tone="success">검증 완료</Badge>} />
            <div className="space-y-4 p-5">
              <div className="flex items-center gap-3">
                {current?.kind === "audio" ? <FileAudio className="size-5 text-accent-400" /> : <FileMusic className="size-5 text-accent-400" />}
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium" data-testid="current-source">{current!.original_filename}</p>
                  <p className="text-xs text-ink-400">
                    {current!.format.toUpperCase()} · {formatBytes(current!.size_bytes)} · {formatDuration(current!.duration_s)}
                    {current!.sample_rate ? ` · ${(current!.sample_rate / 1000).toFixed(1)} kHz` : ""}
                    {current!.channels ? ` · ${current!.channels === 1 ? "모노" : "스테레오"}` : ""} · {formatDate(current!.created_at)}
                  </p>
                </div>
              </div>
              {current!.kind === "audio" && (
                <audio controls preload="none" src={downloadUrl.asset(current!.id)} className="w-full" />
              )}
              <div className="flex justify-end">
                <Link href={`/projects/${project.id}/analysis`} className="inline-flex h-10 items-center gap-2 rounded-md bg-accent-400 px-4 text-sm font-medium text-ink-950 hover:bg-accent-300" data-testid="go-analysis">
                  다음: 음악 분석 <ArrowRight className="size-4" />
                </Link>
              </div>
            </div>
          </Card>
        )}
      </div>

      <aside className="space-y-4">
        <Card className="p-5 text-sm">
          <h3 className="font-medium">어떤 파일이 잘 될까요?</h3>
          <ul className="mt-3 space-y-3 text-ink-400">
            <li><span className="text-ink-100">MIDI · MusicXML</span><br />채보 단계가 없어 가장 정확합니다.</li>
            <li><span className="text-ink-100">팝 · 보컬곡</span><br />멜로디·베이스·코드 골격 추출이 비교적 안정적입니다.</li>
            <li><span className="text-ink-100">합주곡 (오케스트라 · 실내악)</span><br />악기끼리 분리할 수 없어 모든 음을 정확히 뽑기 어렵습니다. ‘골격 보존’ 또는 ‘AI 재편곡’ 모드를 권장합니다.</li>
          </ul>
        </Card>
      </aside>
    </div>
  );
}
