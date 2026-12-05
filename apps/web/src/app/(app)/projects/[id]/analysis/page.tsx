"use client";

import { AlertTriangle, AudioLines, Download, FileJson, FileMusic, Play, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ConfidenceMeter } from "@/components/analysis/Confidence";
import { PianoRoll, partsFromIR } from "@/components/analysis/PianoRoll";
import { StepRow } from "@/components/JobSteps";
import { useProject } from "@/components/project";
import { JobStatusBadge } from "@/components/status";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorBox, Field, ProgressBar, Select, Spinner, Toggle } from "@/components/ui";
import { ApiError, api, downloadUrl } from "@/lib/api";
import { ANALYSIS_ERROR_LABELS, formatBytes, INPUT_CLASS_LABELS, PREPROCESS_WARNINGS, STEM_LABELS, STEP_LABELS } from "@/lib/music";
import type { AnalysisSummary, ArtifactInfo, IRDocument, Job, JobDetail } from "@/lib/types";

const TERMINAL = ["succeeded", "failed", "cancelled"];

export default function AnalysisPage() {
  const { project, reload } = useProject();
  const latest = project.latest_analysis ?? null;
  const [job, setJob] = useState<JobDetail | null>(null);
  const [error, setError] = useState<unknown>(null);
  const running = job ? !TERMINAL.includes(job.status) : latest ? !TERMINAL.includes(latest.status) : false;

  // poll the active job
  useEffect(() => {
    const id = job?.id ?? latest?.id;
    if (!id) return;
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const j = await api<JobDetail>(`/jobs/${id}`);
        if (stop) return;
        setJob(j);
        if (!TERMINAL.includes(j.status)) timer = setTimeout(tick, 1500);
        else void reload();
      } catch (e) {
        if (!stop) setError(e);
      }
    };
    void tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [latest?.id]);

  if (!project.source)
    return (
      <Card>
        <EmptyState icon={<AudioLines className="size-6" />} title="먼저 음원을 업로드하세요"
          action={<Link href={`/projects/${project.id}/upload`} className="text-sm text-accent-400 hover:underline">음원 업로드 →</Link>} />
      </Card>
    );
  if (project.source.kind !== "audio")
    return (
      <Card>
        <EmptyState icon={<FileMusic className="size-6" />} title="MIDI / MusicXML 파일은 음원 분석이 필요 없습니다"
          desc="기호 악보 가져오기(음표·박자·조성 해석)는 Phase 3에서 제공됩니다."
          action={<Link href={`/projects/${project.id}/instruments`} className="text-sm text-accent-400 hover:underline">악기 구성으로 →</Link>} />
      </Card>
    );

  return (
    <div className="space-y-6">
      <ErrorBox error={error} />
      {running && job && <Progress job={job} onCancelled={() => void reload()} />}
      {!running && job?.status === "succeeded" && job.asset_id === project.source.id ? (
        <Result job={job} onRerun={() => setJob(null)} />
      ) : (
        !running && <StartForm last={job ?? latest} onStarted={(j) => { setJob(j); void reload(); }} />
      )}
    </div>
  );
}

function StartForm({ last, onStarted }: { last: Job | JobDetail | null; onStarted: (j: JobDetail) => void }) {
  const { project } = useProject();
  const [separate, setSeparate] = useState(true);
  const [compare, setCompare] = useState(false);
  const [hint, setHint] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function start() {
    setBusy(true);
    setError(null);
    try {
      const j = await api<JobDetail>(`/projects/${project.id}/analyses`, {
        method: "POST",
        json: { separate, compare_models: compare, input_class_hint: hint || null },
      });
      onStarted(j);
    } catch (e) {
      if (e instanceof ApiError && e.code === "JOB_ACTIVE") setError(new Error("이미 처리 중인 작업이 있습니다. 끝난 뒤 다시 시도하세요."));
      else setError(e);
    } finally {
      setBusy(false);
    }
  }
  const failed = last && (last.status === "failed" || last.status === "cancelled") ? last : null;
  return (
    <Card>
      <CardHeader title="음악 분석" sub={`${project.source!.original_filename} — 음원 분리 · 채보 · 템포/조성/코드/구조 분석을 실제 모델로 수행합니다.`} />
      <div className="space-y-5 p-5">
        {failed && (
          <div className="flex items-start gap-2 rounded-md border border-red-900/60 bg-red-950/30 px-3 py-2 text-sm text-red-200" role="alert">
            <AlertTriangle className="mt-0.5 size-4 shrink-0" />
            <span>
              지난 분석이 {failed.status === "cancelled" ? "취소되었습니다" : "실패했습니다"}
              {failed.error_code && <> — {ANALYSIS_ERROR_LABELS[failed.error_code] ?? failed.error_message} <code className="ml-1 text-xs opacity-70">{failed.error_code}</code></>}
            </span>
          </div>
        )}
        <div className="grid gap-5 md:grid-cols-3">
          <Field label="음원 분리 (Demucs)" hint="보컬·베이스·드럼·기타 악기 스템으로 분리합니다. 끄면 원본 믹스로만 분석합니다.">
            <Toggle label="음원 분리" checked={separate} onChange={setSeparate} />
          </Field>
          <Field label="모델 비교 모드" hint="같은 소스에 여러 채보 모델을 실행해 결과를 비교합니다. 처리 시간이 늘어납니다.">
            <Toggle label="모델 비교" checked={compare} onChange={setCompare} />
          </Field>
          <Field label="음원 종류" htmlFor="hint" hint="자동 판별이 틀릴 때만 지정하세요.">
            <Select id="hint" value={hint} onChange={(e) => setHint(e.target.value)}>
              <option value="">자동 판별</option>
              {Object.entries(INPUT_CLASS_LABELS).filter(([k]) => k !== "unknown").map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </Select>
          </Field>
        </div>
        <p className="text-xs text-ink-400">예상 처리 시간: CPU 서버 기준 4분 곡 약 2–4분. 처리 중에도 다른 화면으로 이동할 수 있습니다.</p>
        <ErrorBox error={error} />
        <div className="flex justify-end">
          <Button onClick={() => void start()} loading={busy} data-testid="start-analysis"><Play className="size-4" /> 분석 시작</Button>
        </div>
      </div>
    </Card>
  );
}

function Progress({ job, onCancelled }: { job: JobDetail; onCancelled: () => void }) {
  const [cancelling, setCancelling] = useState(false);
  const current = job.steps.find((s) => s.status === "running");
  return (
    <Card>
      <CardHeader title="분석 진행 중" sub={job.status === "queued" ? "분석 서버의 대기열에서 순서를 기다리는 중…" : current ? `${STEP_LABELS[current.key]?.title ?? current.key} 진행 중…` : ""}
        action={<span className="flex items-center gap-2"><JobStatusBadge job={job} />
          <Button size="sm" variant="danger" loading={cancelling} onClick={async () => { setCancelling(true); try { await api(`/jobs/${job.id}/cancel`, { method: "POST" }); onCancelled(); } finally { setCancelling(false); } }}>취소</Button></span>} />
      <div className="space-y-2 px-5 py-4">
        <ProgressBar value={Number(job.progress)} />
        <p className="font-mono text-xs text-ink-400" data-testid="analysis-progress">{Math.round(Number(job.progress))}%</p>
      </div>
      <ol className="divide-y divide-ink-800 border-t border-ink-800">
        {job.steps.map((s) => <StepRow key={s.key} step={s} />)}
      </ol>
    </Card>
  );
}

function Result({ job, onRerun }: { job: JobDetail; onRerun: () => void }) {
  const { project } = useProject();
  const r = job.result as unknown as AnalysisSummary;
  const [ir, setIr] = useState<IRDocument | null>(null);
  const [irError, setIrError] = useState<unknown>(null);
  const irArt = job.artifacts.find((a) => a.kind === "ir");
  useEffect(() => {
    if (!irArt) return;
    fetch(downloadUrl.artifact(irArt.id), { credentials: "same-origin" })
      .then((res) => { if (!res.ok) throw new Error(`IR ${res.status}`); return res.json(); })
      .then(setIr)
      .catch(setIrError);
  }, [irArt]);
  const a = r.analysis;
  const stems = job.artifacts.filter((x) => x.kind === "stem");

  return (
    <div className="space-y-6" data-testid="analysis-result">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <Badge tone="success">실제 분석 결과</Badge>
        <span className="text-ink-400">{INPUT_CLASS_LABELS[r.input_class] ?? r.input_class} · {r.pipeline} · {r.duration_s.toFixed(1)}초</span>
        <Button size="sm" variant="secondary" className="ml-auto" onClick={onRerun}><RefreshCw className="size-4" /> 옵션 바꿔 다시 분석</Button>
      </div>

      {(r.errors.length > 0 || r.preprocess.warnings.length > 0) && (
        <Card className="border-amber-700/50">
          <CardHeader title="경고 · 오류 기록" sub="분석은 완료되었지만 아래 항목은 품질에 영향을 줄 수 있습니다." />
          <ul className="space-y-1 p-5 text-sm" data-testid="analysis-errors">
            {r.preprocess.warnings.map((w) => <li key={w} className="text-amber-200">⚠ {PREPROCESS_WARNINGS[w] ?? w}</li>)}
            {r.errors.map((e, i) => (
              <li key={i} className="text-red-200">✕ [{STEP_LABELS[e.step]?.title ?? e.step}] {ANALYSIS_ERROR_LABELS[e.code] ?? e.message} <code className="text-xs opacity-60">{e.code}</code></li>
            ))}
          </ul>
        </Card>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="템포" value={`♩ = ${a.bpm.toFixed(1)}`} conf={a.bpm_confidence} alts={a.bpm_alternatives.map(([b, p]) => `${b} (${Math.round(p * 100)}%)`)} testid="stat-bpm" />
        <Stat label="조성" value={a.key} conf={a.key_confidence} alts={a.key_alternatives.map(([k, p]) => `${k} (${Math.round(p * 100)}%)`)} testid="stat-key" />
        <Stat label="박자" value={a.time_signature} conf={a.meter_confidence} note="3/4 · 4/4만 판별 (6/8 등은 미지원)" testid="stat-meter" />
        <Stat label="음표" value={`${r.transcription.ir_note_count}개`} conf={null}
          note={`저신뢰 ${r.transcription.low_confidence_notes}개 · 코드 ${a.chord_summary.count}개`} testid="stat-notes" />
      </div>

      <Card>
        <CardHeader title="피아노 롤 · 코드 · 구간" sub="음표를 클릭하면 해당 위치부터 재생합니다. 신뢰도는 모델 기반 상대 지표이며 정확도로 보정되지 않았습니다." />
        <div className="p-4">
          {irError ? <ErrorBox error={irError} /> : !ir ? <Spinner label="IR 불러오는 중…" /> : <RollWithPlayer ir={ir} stems={stems} />}
        </div>
      </Card>

      <ModelComparison r={r} />

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="전처리 · 음원 분리" />
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 p-5 text-sm">
            <dt className="text-ink-400">원본</dt><dd>{r.preprocess.source.codec} · {r.preprocess.source.sample_rate} Hz · {r.preprocess.source.channels}ch</dd>
            <dt className="text-ink-400">채널 처리</dt><dd>{r.preprocess.channel_layout}</dd>
            <dt className="text-ink-400">음량 (원본)</dt><dd>{r.preprocess.loudness_lufs_in ?? "—"} LUFS → 정규화 {r.preprocess.normalization_gain_db > 0 ? "+" : ""}{r.preprocess.normalization_gain_db} dB</dd>
            <dt className="text-ink-400">분리 모델</dt><dd>{r.separation.model ?? (r.separation.enabled ? "실패" : "사용 안 함")}</dd>
            {r.separation.runtime_s != null && <><dt className="text-ink-400">분리 시간</dt><dd>{r.separation.runtime_s}s · 재합성 SNR {r.separation.reconstruction_snr_db} dB</dd></>}
          </dl>
          {r.separation.quality && (
            <table className="w-full border-t border-ink-800 text-xs">
              <thead className="text-ink-400"><tr><th className="px-5 py-2 text-left font-normal">스템</th><th className="text-right font-normal">에너지 비중</th><th className="text-right font-normal">등장 비율</th><th className="px-5 text-right font-normal">누화 추정</th></tr></thead>
              <tbody>
                {Object.entries(r.separation.quality).map(([k, q]) => (
                  <tr key={k} className="border-t border-ink-800/60"><td className="px-5 py-1.5">{STEM_LABELS[k] ?? k}</td><td className="text-right font-mono">{(q.energy_share * 100).toFixed(1)}%</td><td className="text-right font-mono">{(q.presence * 100).toFixed(0)}%</td><td className="px-5 text-right font-mono">{q.leakage.toFixed(2)}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card>
          <CardHeader title="파일" sub="원본과 분리된 스템이 모두 보존됩니다." />
          <ul className="divide-y divide-ink-800">
            {project.source && <FileRow href={downloadUrl.asset(project.source.id)} label={`원본 · ${project.source.original_filename}`} sub={formatBytes(project.source.size_bytes)} icon={<AudioLines className="size-4" />} />}
            {job.artifacts.filter((x) => x.kind !== "stem").map((x) => <ArtifactRow key={x.id} a={x} />)}
            {stems.map((x) => <ArtifactRow key={x.id} a={x} />)}
          </ul>
        </Card>
      </div>
    </div>
  );
}

function Stat({ label, value, conf, alts, note, testid }: { label: string; value: string; conf: number | null; alts?: string[]; note?: string; testid: string }) {
  return (
    <Card className="p-4" >
      <p className="text-xs text-ink-400">{label}</p>
      <p className="mt-1 font-mono text-xl" data-testid={testid}>{value}</p>
      {conf !== null && <ConfidenceMeter value={conf} className="mt-2" />}
      {alts && alts.length > 0 && <p className="mt-1 truncate text-[11px] text-ink-400" title={alts.join(", ")}>다른 후보: {alts.slice(0, 2).join(", ")}</p>}
      {note && <p className="mt-1 text-[11px] text-ink-400">{note}</p>}
    </Card>
  );
}

function RollWithPlayer({ ir, stems }: { ir: IRDocument; stems: ArtifactInfo[] }) {
  const { project } = useProject();
  const parts = useMemo(() => partsFromIR(ir), [ir]);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [src, setSrc] = useState<string>("mix");
  const [time, setTime] = useState(0);
  const audio = useRef<HTMLAudioElement>(null);
  const url = src === "mix" ? downloadUrl.asset(project.source!.id) : downloadUrl.artifact(stems.find((s) => s.filename === `stem-${src}.flac`)!.id);
  const seek = useCallback((t: number) => {
    if (audio.current) {
      audio.current.currentTime = t;
      void audio.current.play().catch(() => undefined);
    }
    setTime(t);
  }, []);
  useEffect(() => {
    let raf = 0;
    const loop = () => {
      if (audio.current) setTime(audio.current.currentTime);
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, []);
  const chord = ir.global.chords.find((c) => c.time_s <= time && time < c.end_s);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <audio ref={audio} src={url} controls preload="metadata" className="h-9 min-w-64 flex-1" data-testid="analysis-audio" />
        <Select aria-label="재생 소스" value={src} onChange={(e) => { const t = audio.current?.currentTime ?? 0; setSrc(e.target.value); setTimeout(() => { if (audio.current) audio.current.currentTime = t; }, 50); }} className="w-40">
          <option value="mix">원본</option>
          {stems.map((s) => { const k = s.filename.replace("stem-", "").replace(".flac", ""); return <option key={k} value={k}>스템: {STEM_LABELS[k] ?? k}</option>; })}
        </Select>
        <span className="font-mono text-sm text-ink-300" aria-live="polite">{chord?.root ? chord.label.replace(":maj", "").replace(":min", "m") : "—"}{chord?.roman ? <span className="ml-1 text-ink-400">({chord.roman})</span> : null}</span>
      </div>
      <div className="flex flex-wrap gap-2 text-xs">
        {parts.map((p) => (
          <label key={p.id} className="flex items-center gap-1.5 rounded border border-ink-700 px-2 py-1">
            <input type="checkbox" checked={!hidden.has(p.id)} onChange={(e) => setHidden((h) => { const n = new Set(h); if (e.target.checked) n.delete(p.id); else n.add(p.id); return n; })} />
            {p.name} <span className="text-ink-400">({p.notes.length})</span>
          </label>
        ))}
      </div>
      <PianoRoll ir={ir} parts={parts} hidden={hidden} time={time} onSeek={seek} />
    </div>
  );
}

function ModelComparison({ r }: { r: AnalysisSummary }) {
  const roles = Object.keys(r.transcription.comparison);
  return (
    <Card>
      <CardHeader title="채보 모델" sub="역할별로 실제 사용된 모델(★)과 비교 실행된 모델입니다. 일치도는 모델 간 음표 F1(정답 아님)입니다." />
      <div className="overflow-x-auto">
        <table className="w-full text-sm" data-testid="model-table">
          <thead className="text-xs text-ink-400">
            <tr><th className="px-5 py-2 text-left font-normal">역할</th><th className="text-left font-normal">모델 @ 소스</th><th className="text-right font-normal">음표</th><th className="text-right font-normal">평균 동시음</th><th className="text-right font-normal">음역</th><th className="text-right font-normal">평균 확신도</th><th className="px-5 text-right font-normal">시간</th></tr>
          </thead>
          <tbody>
            {r.transcription.results.map((t) => {
              const key = `${t.model}@${t.stem}`;
              const role = t.params.role ?? "";
              const primary = r.transcription.primary[role] === key;
              return (
                <tr key={`${role}-${key}`} className="border-t border-ink-800/60">
                  <td className="px-5 py-2">{{ melody: "멜로디", bass: "베이스", harmony: "화성" }[role] ?? role}</td>
                  <td>{primary ? "★ " : ""}<span className="font-mono">{t.model}</span> @ {STEM_LABELS[t.stem] ?? t.stem}</td>
                  <td className="text-right font-mono">{t.stats.note_count}</td>
                  <td className="text-right font-mono">{t.stats.polyphony_mean.toFixed(2)}</td>
                  <td className="text-right font-mono">{t.stats.pitch_min ?? "—"}–{t.stats.pitch_max ?? "—"}</td>
                  <td className="text-right font-mono">{t.stats.confidence_mean != null ? `${Math.round(t.stats.confidence_mean * 100)}%` : "—"}</td>
                  <td className="px-5 text-right font-mono">{t.runtime_s.toFixed(1)}s</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {roles.length > 0 && (
        <div className="grid gap-4 border-t border-ink-800 p-5 md:grid-cols-2">
          {roles.map((role) => {
            const m = r.transcription.comparison[role]!;
            const keys = Object.keys(m);
            return (
              <div key={role}>
                <p className="mb-1 text-xs text-ink-400">{role} 모델 간 일치도 (F1)</p>
                <table className="text-xs">
                  <tbody>
                    {keys.map((a) => (
                      <tr key={a}><td className="pr-3 font-mono text-ink-300">{a}</td>
                        {keys.map((b) => <td key={b} className="px-2 text-right font-mono" style={{ opacity: a === b ? 0.35 : 1 }}>{m[a]![b]!.toFixed(2)}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

function FileRow({ href, label, sub, icon }: { href: string; label: string; sub: string; icon: React.ReactNode }) {
  return (
    <li className="flex items-center gap-3 px-5 py-2.5 text-sm">
      <span className="text-accent-400">{icon}</span>
      <span className="min-w-0 flex-1 truncate">{label}<span className="ml-2 text-xs text-ink-400">{sub}</span></span>
      <a href={href} download className="inline-flex items-center gap-1 text-xs text-accent-400 hover:underline"><Download className="size-3.5" />다운로드</a>
    </li>
  );
}

function ArtifactRow({ a }: { a: ArtifactInfo }) {
  const label = a.kind === "ir" ? "Musical IR (JSON)" : a.kind === "analysis_json" ? "분석 요약 (JSON)" : a.kind === "stem" ? `스템 · ${STEM_LABELS[a.filename.replace("stem-", "").replace(".flac", "")] ?? a.filename}` : a.kind === "transcription_midi" ? `채보 MIDI · ${a.filename.replace("transcription-", "").replace(".mid", "")}` : a.filename;
  const icon = a.kind === "stem" ? <AudioLines className="size-4" /> : a.kind === "transcription_midi" ? <FileMusic className="size-4" /> : <FileJson className="size-4" />;
  return <FileRow href={downloadUrl.artifact(a.id)} label={label} sub={formatBytes(a.size_bytes)} icon={icon} />;
}
