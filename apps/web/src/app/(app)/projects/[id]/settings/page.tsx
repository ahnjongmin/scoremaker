"use client";

import clsx from "clsx";
import { Info, Play, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useProject } from "@/components/project";
import { Badge, Button, Card, CardHeader, ErrorBox, Field, Input, Segmented, Select, Spinner, Toggle } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { DIFFICULTIES, KEYS, MODE_INFO, ROLE_LABELS, STYLE_LABELS, TECHNIQUE_LABELS } from "@/lib/music";
import type { Arrangement, ArrangementSettings, Ensemble, JobDetail, ResolvedMember, Role } from "@/lib/types";

type Mode = keyof typeof MODE_INFO;
type Constraint = ArrangementSettings["constraints"] extends (infer C)[] | undefined ? C : never;

const DEFAULTS: Required<ArrangementSettings> = {
  mode: "rearrangement",
  style: "classical_chamber",
  difficulty: "intermediate",
  fidelity: 70,
  key: { preserve: true, target: null },
  tempo: { preserve: true, target_bpm: null },
  constraints: [],
  seed: 0,
  plan_override: null,
};

export default function SettingsPage() {
  const { project, reload } = useProject();
  const router = useRouter();
  const [arr, setArr] = useState<Arrangement | null>(null);
  const [name, setName] = useState("편곡 1");
  const [s, setS] = useState<Required<ArrangementSettings>>(DEFAULTS);
  const [members, setMembers] = useState<{ id: string; resolved: ResolvedMember }[] | null>(null);
  const [busy, setBusy] = useState<"save" | "run" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [savedAt, setSavedAt] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api<Arrangement[]>(`/projects/${project.id}/arrangements`), api<Ensemble>(`/projects/${project.id}/ensemble`)])
      .then(([list, ens]) => {
        const last = list[list.length - 1];
        if (last) {
          setArr(last);
          setName(last.name);
          setS({ ...DEFAULTS, ...(last.settings as ArrangementSettings) } as Required<ArrangementSettings>);
        }
        setMembers(ens.members.map((m) => ({ id: m.id, resolved: m.resolved as unknown as ResolvedMember })));
      })
      .catch(setError);
  }, [project.id]);

  const set = <K extends keyof ArrangementSettings>(k: K, v: Required<ArrangementSettings>[K]) => setS((cur) => ({ ...cur, [k]: v }));
  const preservation = s.mode !== "rearrangement";

  async function save(): Promise<Arrangement | null> {
    const body = { name, settings: { ...s, fidelity: preservation ? 100 : s.fidelity } };
    const saved = arr
      ? await api<Arrangement>(`/arrangements/${arr.id}`, { method: "PUT", json: body })
      : await api<Arrangement>(`/projects/${project.id}/arrangements`, { method: "POST", json: body });
    setArr(saved);
    setSavedAt(new Date().toLocaleTimeString("ko-KR"));
    return saved;
  }

  async function onSave() {
    setBusy("save");
    setError(null);
    try {
      await save();
      await reload();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  async function onRun() {
    setBusy("run");
    setError(null);
    try {
      const saved = await save();
      const job = await api<JobDetail>(`/arrangements/${saved!.id}/run`, { method: "POST" });
      await reload();
      router.push(`/projects/${project.id}/processing?job=${job.id}`);
    } catch (e) {
      if (e instanceof ApiError) {
        const msg: Record<string, string> = {
          NO_SOURCE: "먼저 음원 또는 악보 파일을 업로드하세요.",
          NO_ENSEMBLE: "먼저 악기 구성을 저장하세요.",
          JOB_ACTIVE: "이미 처리 중인 작업이 있습니다.",
          MOCK_NOT_ALLOWED: "운영 환경에서는 테스트 파이프라인을 실행할 수 없습니다.",
          NO_ANALYSIS: "편곡은 음악 분석 결과로 만듭니다. 먼저 ‘분석’ 단계에서 음원 분석을 실행하세요.",
          INVALID_CONSTRAINT: "제약 조건이 현재 편성에 없는 악기를 가리킵니다. 확인해 주세요.",
        };
        setError(new Error(msg[e.code] ?? e.detail));
      } else setError(e);
      setBusy(null);
    }
  }

  if (!members) return error ? <ErrorBox error={error} /> : <Spinner />;

  const ready = project.progress.has_source && members.length > 0;

  return (
    <div className="space-y-6">
      {s.plan_override && (
        <div role="note" data-testid="plan-override-note" className="flex flex-wrap items-center gap-3 rounded-lg border border-accent-400/40 bg-accent-400/5 px-4 py-3 text-sm">
          <Info className="size-4 shrink-0 text-accent-400" />
          <p className="flex-1">결과 화면에서 수정한 역할 배분이 저장되어 있어, 다시 편곡할 때 자동 계획 대신 사용됩니다. 모드·스타일만 바꾸고 역할은 자동으로 정하려면 해제하세요.</p>
          <Button variant="secondary" size="sm" onClick={() => set("plan_override", null)}>수정한 역할 배분 해제</Button>
        </div>
      )}
      <Card>
        <CardHeader title="편곡 모드" sub="두 모드는 같은 분석 결과를 사용하지만 편곡 정책이 다릅니다." />
        <div className="grid gap-3 p-5 md:grid-cols-3" role="radiogroup" aria-label="편곡 모드">
          {(Object.keys(MODE_INFO) as Mode[]).map((m) => (
            <button key={m} role="radio" aria-checked={s.mode === m} onClick={() => set("mode", m)}
              className={clsx("rounded-lg border p-4 text-left transition-colors",
                s.mode === m ? "border-accent-400 bg-accent-400/5" : "border-ink-700 hover:border-ink-600")}>
              <div className="flex items-center justify-between">
                <p className="font-medium">{MODE_INFO[m].title}</p>
                {s.mode === m && <span className="size-2 rounded-full bg-accent-400" />}
              </div>
              <p className="text-[11px] tracking-wide text-ink-400">{MODE_INFO[m].sub}</p>
              <p className="mt-2 text-sm text-ink-300">{MODE_INFO[m].desc}</p>
            </button>
          ))}
        </div>
        {project.source?.kind === "audio" && s.mode === "preservation" && (
          <p className="mx-5 mb-5 flex gap-2 rounded-md border border-sky-900/60 bg-sky-950/30 px-3 py-2 text-xs text-sky-200">
            <Info className="mt-0.5 size-3.5 shrink-0" /> 여러 악기가 섞인 합주 음원은 모든 음을 정확히 채보하기 어렵습니다. 원곡 보존 결과에 신뢰도 경고가 표시될 수 있으며, ‘골격 보존’이 더 안정적일 수 있습니다.
          </p>
        )}
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="스타일 · 난이도" />
          <div className="space-y-5 p-5">
            <Field label="편곡 이름" htmlFor="arr-name">
              <Input id="arr-name" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Field label="편곡 스타일" htmlFor="style">
              <Select id="style" value={s.style} onChange={(e) => set("style", e.target.value as typeof s.style)}>
                {Object.entries(STYLE_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </Select>
            </Field>
            <Field label="전체 난이도" hint="악기별 난이도 설정이 우선합니다.">
              <Segmented ariaLabel="전체 난이도" value={s.difficulty} options={DIFFICULTIES} onChange={(v) => set("difficulty", v)} />
            </Field>
            <Field label={<>원곡 유사도 <span className="ml-1 font-mono text-accent-300">{preservation ? 100 : s.fidelity}</span></>}
              hint={preservation ? "원곡 보존 모드에서는 항상 100입니다." : s.fidelity >= 80 ? "멜로디와 화성을 그대로, 텍스처만 새로" : s.fidelity >= 50 ? "멜로디 장식·대리 코드 허용" : "리하모니제이션·변주까지 허용"}>
              <input type="range" min={0} max={100} step={5} aria-label="원곡 유사도" disabled={preservation}
                value={preservation ? 100 : s.fidelity} onChange={(e) => set("fidelity", Number(e.target.value))} className="w-full disabled:opacity-40" />
            </Field>
          </div>
        </Card>

        <Card>
          <CardHeader title="조성 · 템포" />
          <div className="space-y-5 p-5">
            <div className="flex items-center justify-between gap-4">
              <div>
                <p className="text-sm font-medium">원곡 조성 유지</p>
                <p className="text-xs text-ink-400">끄면 편성에 맞는 다른 조로 옮깁니다.</p>
              </div>
              <Toggle label="원곡 조성 유지" checked={s.key.preserve ?? true} onChange={(v) => set("key", { preserve: v, target: v ? null : s.key.target ?? "D major" })} />
            </div>
            {!s.key.preserve && (
              <Field label="목표 조성" htmlFor="key">
                <Select id="key" value={s.key.target ?? "D major"} onChange={(e) => set("key", { preserve: false, target: e.target.value })}>
                  {KEYS.map((k) => <option key={k} value={k}>{k.replace("major", "장조").replace("minor", "단조")}</option>)}
                </Select>
              </Field>
            )}
            <div className="flex items-center justify-between gap-4 border-t border-ink-800 pt-5">
              <div>
                <p className="text-sm font-medium">원곡 템포 유지</p>
                <p className="text-xs text-ink-400">끄면 지정한 BPM으로 악보를 만듭니다.</p>
              </div>
              <Toggle label="원곡 템포 유지" checked={s.tempo.preserve ?? true} onChange={(v) => set("tempo", { preserve: v, target_bpm: v ? null : s.tempo.target_bpm ?? 90 })} />
            </div>
            {!s.tempo.preserve && (
              <Field label="목표 템포 (BPM)" htmlFor="bpm" hint="30–300">
                <Input id="bpm" type="number" min={30} max={300} value={s.tempo.target_bpm ?? 90}
                  onChange={(e) => set("tempo", { preserve: false, target_bpm: Number(e.target.value) })} />
              </Field>
            )}
          </div>
        </Card>
      </div>

      <Constraints members={members} value={s.constraints} onChange={(c) => set("constraints", c)} />

      <ErrorBox error={error} />
      <div className="sticky bottom-4 flex flex-wrap items-center justify-end gap-3 rounded-lg border border-ink-800 bg-ink-900/90 p-3 backdrop-blur">
        {savedAt && <span className="mr-auto text-xs text-ink-400">저장됨 · {savedAt}</span>}
        {!ready && (
          <span className="mr-auto text-xs text-amber-300">
            {!project.progress.has_source ? <Link href={`/projects/${project.id}/upload`} className="underline">음원 업로드</Link> : <Link href={`/projects/${project.id}/instruments`} className="underline">악기 구성</Link>}
            이 필요합니다.
          </span>
        )}
        <Button variant="secondary" onClick={() => void onSave()} loading={busy === "save"}>설정 저장</Button>
        <Button onClick={() => void onRun()} loading={busy === "run"} disabled={!ready}>
          <Play className="size-4" /> 저장하고 처리 시작
        </Button>
      </div>
    </div>
  );
}

function Constraints({ members, value, onChange }: { members: { id: string; resolved: ResolvedMember }[]; value: Constraint[]; onChange: (c: Constraint[]) => void }) {
  const first = members[0];
  const add = () => first && onChange([...value, { type: "role_lock", member_id: first.id, role: first.resolved.role }]);
  const upd = (i: number, c: Constraint) => onChange(value.map((x, j) => (j === i ? c : x)));
  const byId = Object.fromEntries(members.map((m) => [m.id, m.resolved]));

  return (
    <Card>
      <CardHeader title="사용자 제약 조건" sub="특정 악기의 역할 고정, 쉼 구간, 금지 주법을 지정합니다." action={<Badge>{value.length}개</Badge>} />
      <div className="space-y-3 p-5">
        {value.map((c, i) => {
          const m = byId[c.member_id];
          const orphan = !m;
          return (
            <div key={i} className={clsx("flex flex-wrap items-end gap-3 rounded-lg border p-3", orphan ? "border-red-900/60" : "border-ink-800")}>
              <Field label="종류">
                <Select value={c.type} onChange={(e) => {
                  const t = e.target.value as Constraint["type"];
                  upd(i, t === "role_lock" ? { type: t, member_id: c.member_id, role: m?.role ?? "melody" }
                    : t === "rest" ? { type: t, member_id: c.member_id, measures: [1, 8] }
                    : { type: t, member_id: c.member_id, technique: m?.techniques[0] ?? "pizzicato" });
                }}>
                  <option value="role_lock">역할 고정</option>
                  <option value="rest">쉼 구간</option>
                  <option value="technique_forbid">주법 금지</option>
                </Select>
              </Field>
              <Field label="악기">
                <Select value={c.member_id} onChange={(e) => upd(i, { ...c, member_id: e.target.value })}>
                  {orphan && <option value={c.member_id}>(삭제된 악기)</option>}
                  {members.map((mm, k) => <option key={mm.id} value={mm.id}>{k + 1}. {mm.resolved.label}</option>)}
                </Select>
              </Field>
              {c.type === "role_lock" && (
                <Field label="역할">
                  <Select value={c.role} onChange={(e) => upd(i, { ...c, role: e.target.value as Role })}>
                    {Object.entries(ROLE_LABELS).map(([r, l]) => <option key={r} value={r}>{l}</option>)}
                  </Select>
                </Field>
              )}
              {c.type === "rest" && (
                <>
                  <Field label="시작 마디"><Input type="number" min={1} className="w-24" value={c.measures[0]} onChange={(e) => upd(i, { ...c, measures: [Number(e.target.value), c.measures[1]] })} /></Field>
                  <Field label="끝 마디"><Input type="number" min={1} className="w-24" value={c.measures[1]} onChange={(e) => upd(i, { ...c, measures: [c.measures[0], Number(e.target.value)] })} /></Field>
                </>
              )}
              {c.type === "technique_forbid" && (
                <Field label="주법">
                  <Select value={c.technique} onChange={(e) => upd(i, { ...c, technique: e.target.value })}>
                    {(m?.techniques ?? [c.technique]).map((t) => <option key={t} value={t}>{TECHNIQUE_LABELS[t] ?? t}</option>)}
                  </Select>
                </Field>
              )}
              <Button variant="ghost" size="sm" className="ml-auto" aria-label="제약 삭제" onClick={() => onChange(value.filter((_, j) => j !== i))}>
                <Trash2 className="size-4" />
              </Button>
            </div>
          );
        })}
        <Button variant="secondary" size="sm" onClick={add} disabled={!first}><Plus className="size-4" /> 제약 추가</Button>
      </div>
    </Card>
  );
}
