"use client";

import clsx from "clsx";
import { ArrowDown, ArrowRight, ArrowUp, ChevronDown, Minus, Plus, RotateCcw, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { useProject } from "@/components/project";
import { RangeBar } from "@/components/RangeBar";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorBox, Field, Input, Segmented, Select, Spinner } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { defaults, effective, fromConfig, newKey, PRESETS, toConfig, type MemberDraft } from "@/lib/ensemble";
import { DIFFICULTIES, FAMILY_LABELS, noteName, noteOptions, ROLE_LABELS, TECHNIQUE_LABELS } from "@/lib/music";
import type { Ensemble, Instrument, InstrumentProfile, PitchRange, Role } from "@/lib/types";

export default function InstrumentsPage() {
  const { project, reload } = useProject();
  const router = useRouter();
  const [profiles, setProfiles] = useState<Record<string, InstrumentProfile> | null>(null);
  const [order, setOrder] = useState<string[]>([]);
  const [members, setMembers] = useState<MemberDraft[]>([]);
  const [openKey, setOpenKey] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    Promise.all([api<Instrument[]>("/instruments"), api<Ensemble>(`/projects/${project.id}/ensemble`)])
      .then(([list, ens]) => {
        setProfiles(Object.fromEntries(list.map((i) => [i.id, i.profile as unknown as InstrumentProfile])));
        setOrder(list.map((i) => i.id));
        setMembers(ens.members.map((m) => fromConfig(m.config)));
      })
      .catch(setError);
  }, [project.id]);

  const update = (key: string, patch: Partial<MemberDraft>) => {
    setMembers((ms) => ms.map((m) => (m.key === key ? { ...m, ...patch } : m)));
    setDirty(true);
    setSaved(false);
  };

  function add(instrument_id: string, extra: Partial<MemberDraft> = {}) {
    const m: MemberDraft = { key: newKey(), instrument_id, label: "", players: 1, difficulty: "intermediate", ...extra };
    setMembers((ms) => [...ms, m]);
    setOpenKey(m.key);
    setDirty(true);
  }

  function applyPreset(i: number) {
    const preset = PRESETS[i]!;
    if (members.length && !confirm(`현재 편성을 '${preset.name}' 프리셋으로 바꿀까요?`)) return;
    setMembers(preset.members.map((m) => ({ key: newKey(), instrument_id: m.instrument_id, label: m.label ?? "", players: 1, difficulty: "intermediate", role: m.role })));
    setOpenKey(null);
    setDirty(true);
  }

  function move(idx: number, d: -1 | 1) {
    setMembers((ms) => {
      const next = [...ms];
      const j = idx + d;
      if (j < 0 || j >= next.length) return ms;
      [next[idx], next[j]] = [next[j]!, next[idx]!];
      return next;
    });
    setDirty(true);
  }

  async function save(goNext: boolean) {
    if (!profiles) return;
    setSaving(true);
    setError(null);
    try {
      await api(`/projects/${project.id}/ensemble`, {
        method: "PUT",
        json: { members: members.map((m) => toConfig(profiles[m.instrument_id]!, m)) },
      });
      setDirty(false);
      setSaved(true);
      await reload();
      if (goNext) router.push(`/projects/${project.id}/settings`);
    } catch (e) {
      if (e instanceof ApiError && e.errors[0]) {
        const idx = e.errors[0].loc[1];
        setError(new Error(`${typeof idx === "number" ? `${idx + 1}번째 악기: ` : ""}${e.detail}`));
      } else setError(e);
    } finally {
      setSaving(false);
    }
  }

  const totalPlayers = useMemo(() => members.reduce((n, m) => n + m.players, 0), [members]);

  if (!profiles) return error ? <ErrorBox error={error} /> : <Spinner />;

  return (
    <div className="grid gap-6 lg:grid-cols-[17rem_1fr]">
      <aside className="space-y-4">
        <Card>
          <CardHeader title="악기 추가" sub="클릭해서 편성에 추가" />
          <ul className="max-h-[32rem] overflow-y-auto p-2">
            {order.map((id) => {
              const p = profiles[id]!;
              return (
                <li key={id}>
                  <button onClick={() => add(id)} className="flex w-full items-center gap-3 rounded-md px-3 py-2.5 text-left hover:bg-ink-850" aria-label={`${p.names.ko} 추가`}>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium">{p.names.ko} <span className="text-xs font-normal text-ink-400">{p.names.en}</span></p>
                      <p className="text-xs text-ink-400">{FAMILY_LABELS[p.family] ?? p.family} · {noteName(p.range.absolute.min)}–{noteName(p.range.absolute.max)}
                        {p.transposition.chromatic % 12 !== 0 && <span className="ml-1 text-ink-500">· 이조악기</span>}</p>
                    </div>
                    <Plus className="size-4 text-ink-400" aria-hidden />
                  </button>
                </li>
              );
            })}
          </ul>
        </Card>
        <Card>
          <CardHeader title="편성 프리셋" />
          <div className="flex flex-wrap gap-2 p-4">
            {PRESETS.map((p, i) => (
              <button key={p.name} onClick={() => applyPreset(i)} className="rounded-full border border-ink-700 px-3 py-1 text-xs text-ink-300 hover:border-accent-400 hover:text-accent-300">
                {p.name}
              </button>
            ))}
          </div>
        </Card>
      </aside>

      <div className="space-y-4">
        <Card>
          <CardHeader
            title={`편성 (${members.length}개 악기 · ${totalPlayers}명)`}
            sub="총보 순서대로 정렬됩니다. 악기를 펼쳐 음역·난이도·주법·역할을 조정하세요."
            action={dirty ? <Badge tone="warning">저장 안 됨</Badge> : saved ? <Badge tone="success">저장됨</Badge> : null}
          />
          {members.length === 0 ? (
            <EmptyState icon={<Plus className="size-6" />} title="악기를 추가하세요" desc="왼쪽 목록이나 프리셋에서 시작할 수 있습니다." />
          ) : (
            <ul className="divide-y divide-ink-800">
              {members.map((m, idx) => (
                <MemberRow
                  key={m.key}
                  m={m}
                  idx={idx}
                  count={members.length}
                  profile={profiles[m.instrument_id]!}
                  open={openKey === m.key}
                  onToggle={() => setOpenKey(openKey === m.key ? null : m.key)}
                  onChange={(patch) => update(m.key, patch)}
                  onMove={(d) => move(idx, d)}
                  onRemove={() => { setMembers((ms) => ms.filter((x) => x.key !== m.key)); setDirty(true); }}
                />
              ))}
            </ul>
          )}
        </Card>
        <ErrorBox error={error} />
        <div className="sticky bottom-4 flex justify-end gap-2 rounded-lg border border-ink-800 bg-ink-900/90 p-3 backdrop-blur">
          <Button variant="secondary" onClick={() => void save(false)} loading={saving} disabled={!members.length || !dirty}>저장</Button>
          <Button onClick={() => void save(true)} loading={saving} disabled={!members.length}>
            저장하고 편곡 설정 <ArrowRight className="size-4" />
          </Button>
        </div>
      </div>
    </div>
  );
}

function MemberRow({
  m, idx, count, profile, open, onToggle, onChange, onMove, onRemove,
}: {
  m: MemberDraft; idx: number; count: number; profile: InstrumentProfile; open: boolean;
  onToggle: () => void; onChange: (p: Partial<MemberDraft>) => void; onMove: (d: -1 | 1) => void; onRemove: () => void;
}) {
  const eff = effective(profile, m);
  const def = defaults(profile, m);
  const abs = profile.range.absolute;
  const label = m.label || profile.names.ko;
  const isMono = profile.polyphony.max_simultaneous === 1;

  const setRange = (k: "min" | "max", v: number) => {
    const r: PitchRange = { ...eff.range, [k]: v };
    if (r.min > r.max) return;
    const c = { min: Math.max(eff.comfortable.min, r.min), max: Math.min(eff.comfortable.max, r.max) };
    onChange({ range: r, comfortable: m.comfortable ? (c.min <= c.max ? c : r) : undefined });
  };
  const setComfort = (k: "min" | "max", v: number) => {
    const c: PitchRange = { ...eff.comfortable, [k]: v };
    if (c.min <= c.max) onChange({ comfortable: c });
  };
  const toggleTech = (t: string) => {
    const cur = new Set(eff.techniques);
    if (cur.has(t)) cur.delete(t);
    else cur.add(t);
    onChange({ techniques: profile.techniques.available.filter((x) => cur.has(x)) });
  };

  return (
    <li data-testid="ensemble-member">
      <div className="flex items-center gap-3 px-5 py-3">
        <span className="w-5 text-right font-mono text-xs text-ink-600">{idx + 1}</span>
        <button onClick={onToggle} className="flex min-w-0 flex-1 items-center gap-3 text-left" aria-expanded={open}>
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium">{label}{m.players > 1 && <span className="ml-1 text-ink-400">× {m.players}</span>}</p>
            <p className="truncate text-xs text-ink-400">
              {DIFFICULTIES.find((d) => d.value === m.difficulty)?.label} · {ROLE_LABELS[eff.role]} · {noteName(eff.range.min)}–{noteName(eff.range.max)}
            </p>
          </div>
          <ChevronDown className={clsx("size-4 text-ink-400 transition-transform", open && "rotate-180")} aria-hidden />
        </button>
        <div className="flex items-center">
          <Button variant="ghost" size="sm" aria-label="위로" disabled={idx === 0} onClick={() => onMove(-1)}><ArrowUp className="size-4" /></Button>
          <Button variant="ghost" size="sm" aria-label="아래로" disabled={idx === count - 1} onClick={() => onMove(1)}><ArrowDown className="size-4" /></Button>
          <Button variant="ghost" size="sm" aria-label={`${label} 삭제`} onClick={onRemove}><Trash2 className="size-4" /></Button>
        </div>
      </div>

      {open && (
        <div className="grid gap-5 border-t border-ink-800 bg-ink-850/50 px-5 py-5 md:grid-cols-2">
          <Field label="파트 이름" htmlFor={`${m.key}-label`}>
            <Input id={`${m.key}-label`} maxLength={60} placeholder={profile.names.ko} value={m.label} onChange={(e) => onChange({ label: e.target.value })} />
          </Field>
          <Field label="연주자 수" hint={m.players > 1 ? "2명 이상이면 필요 시 디비지(divisi)로 나눌 수 있습니다." : undefined}>
            <div className="flex items-center gap-2">
              <Button variant="secondary" size="sm" aria-label="연주자 수 줄이기" onClick={() => onChange({ players: Math.max(1, m.players - 1) })}><Minus className="size-4" /></Button>
              <span className="w-8 text-center tabular-nums" aria-live="polite">{m.players}</span>
              <Button variant="secondary" size="sm" aria-label="연주자 수 늘리기" onClick={() => onChange({ players: Math.min(32, m.players + 1) })}><Plus className="size-4" /></Button>
            </div>
          </Field>
          <Field label="난이도">
            <Segmented ariaLabel="난이도" size="sm" value={m.difficulty} options={DIFFICULTIES}
              onChange={(v) => onChange({ difficulty: v, comfortable: undefined, techniques: undefined, max_simultaneous: undefined })} />
          </Field>
          <Field label="음악적 역할" htmlFor={`${m.key}-role`} hint={!m.role ? `기본값: ${ROLE_LABELS[profile.default_role]}` : undefined}>
            <Select id={`${m.key}-role`} value={m.role ?? ""} onChange={(e) => onChange({ role: (e.target.value || undefined) as Role | undefined })}>
              <option value="">자동 ({ROLE_LABELS[profile.default_role]})</option>
              {profile.roles_suitable.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
            </Select>
          </Field>

          <div className="space-y-3 md:col-span-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium tracking-wide text-ink-300">음역</span>
              {(m.range || m.comfortable) && (
                <button className="inline-flex items-center gap-1 text-xs text-ink-400 hover:text-ink-100" onClick={() => onChange({ range: undefined, comfortable: undefined })}>
                  <RotateCcw className="size-3" /> 기본값
                </button>
              )}
            </div>
            <RangeBar absolute={abs} playable={eff.range} comfortable={eff.comfortable} />
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Field label="최저음" htmlFor={`${m.key}-rmin`}>
                <Select id={`${m.key}-rmin`} value={eff.range.min} onChange={(e) => setRange("min", Number(e.target.value))}>
                  {noteOptions(abs.min, eff.range.max).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </Select>
              </Field>
              <Field label="최고음" htmlFor={`${m.key}-rmax`}>
                <Select id={`${m.key}-rmax`} value={eff.range.max} onChange={(e) => setRange("max", Number(e.target.value))}>
                  {noteOptions(eff.range.min, abs.max).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </Select>
              </Field>
              <Field label="편안한 음역 (하)" htmlFor={`${m.key}-cmin`}>
                <Select id={`${m.key}-cmin`} value={eff.comfortable.min} onChange={(e) => setComfort("min", Number(e.target.value))}>
                  {noteOptions(eff.range.min, eff.comfortable.max).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </Select>
              </Field>
              <Field label="편안한 음역 (상)" htmlFor={`${m.key}-cmax`}>
                <Select id={`${m.key}-cmax`} value={eff.comfortable.max} onChange={(e) => setComfort("max", Number(e.target.value))}>
                  {noteOptions(eff.comfortable.min, eff.range.max).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </Select>
              </Field>
            </div>
            <p className="text-xs text-ink-400">
              <span className="mr-3 inline-flex items-center gap-1"><span className="inline-block size-2 rounded-sm bg-ink-700" /> 악기 전체</span>
              <span className="mr-3 inline-flex items-center gap-1"><span className="inline-block size-2 rounded-sm border border-ink-400" /> 연주 가능</span>
              <span className="inline-flex items-center gap-1"><span className="inline-block size-2 rounded-sm bg-accent-400" /> 편안한 음역 (편곡 시 우선 사용)</span>
            </p>
          </div>

          <Field label="최대 동시 음 수" htmlFor={`${m.key}-poly`} hint={isMono ? "단선율 악기입니다." : `기본값 ${def.max_simultaneous} · 최대 ${profile.polyphony.max_simultaneous}`}>
            <Select id={`${m.key}-poly`} disabled={isMono} value={eff.max_simultaneous} onChange={(e) => onChange({ max_simultaneous: Number(e.target.value) })}>
              {Array.from({ length: profile.polyphony.max_simultaneous }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
            </Select>
          </Field>
          <Field label="이조 규칙">
            <p className="flex h-10 items-center text-sm text-ink-300">
              {profile.transposition.chromatic === 0 ? "실음 악기 (이조 없음)" : `${profile.transposition.chromatic}반음 이조`}
              <span className="ml-2 text-xs text-ink-400">· 음자리표: {profile.clefs.allowed.join(", ") || profile.clefs.default}</span>
            </p>
          </Field>

          <div className="space-y-2 md:col-span-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium tracking-wide text-ink-300">허용 주법</span>
              {m.techniques && (
                <button className="inline-flex items-center gap-1 text-xs text-ink-400 hover:text-ink-100" onClick={() => onChange({ techniques: undefined })}>
                  <RotateCcw className="size-3" /> 난이도 기본값
                </button>
              )}
            </div>
            <div className="flex flex-wrap gap-1.5">
              {profile.techniques.available.map((t) => {
                const on = eff.techniques.includes(t);
                return (
                  <button key={t} onClick={() => toggleTech(t)} aria-pressed={on}
                    className={clsx("rounded-full border px-2.5 py-1 text-xs transition-colors",
                      on ? "border-accent-500/60 bg-accent-500/10 text-accent-300" : "border-ink-700 text-ink-400 hover:text-ink-100")}>
                    {TECHNIQUE_LABELS[t] ?? t}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </li>
  );
}
