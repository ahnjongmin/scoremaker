"use client";

import { AlertTriangle, Play, RotateCcw } from "lucide-react";
import { useMemo, useState } from "react";
import { Button } from "@/components/ui";

/** Section × part role editor for the ArrangementPlan; saved as settings.plan_override and re-run. */
export interface PlanAssignment {
  part_id: string;
  role: string;
  pattern: string;
  octave_pref: number;
  staff_roles: string[] | null;
}
export interface PlanSection {
  section_index: number;
  label: string;
  intent: string;
  dynamics: string;
  assignments: PlanAssignment[];
  counterline: boolean;
  reharmonize: boolean;
}
export interface Plan {
  sections: PlanSection[];
  rationale?: string[];
  variant?: string;
  [k: string]: unknown;
}

export const PLAN_ROLE_LABELS: Record<string, string> = {
  melody: "멜로디",
  countermelody: "대선율",
  bass: "베이스",
  harmony_pad: "화성 (지속)",
  harmony_rhythmic: "화성 (리듬)",
  arpeggio: "아르페지오",
  inner_voice: "내성",
  doubling: "중복",
  fill: "필인",
  rest: "쉼",
};

/** The pattern each role gets when the user changes the role (the engine accepts every pattern for every role). */
const DEFAULT_PATTERN: Record<string, string> = {
  melody: "original", countermelody: "counterline", bass: "root_half", harmony_pad: "sustain",
  harmony_rhythmic: "repeated_quarters", arpeggio: "arpeggio_up", inner_voice: "sustain", doubling: "octave_double",
  fill: "original", rest: "original",
};
const KEYBOARD_LH: Record<string, string> = { melody: "harmony_pad", bass: "bass" };

export function PlanEditor({ plan, parts, busy, onRun, onReset, edited }: {
  plan: Plan;
  parts: { label: string; is_keyboard?: boolean }[];
  busy: boolean;
  edited: boolean;
  onRun: (plan: Plan) => void;
  onReset: () => void;
}) {
  const [draft, setDraft] = useState<Plan>(() => structuredClone(plan));
  const dirty = JSON.stringify(draft) !== JSON.stringify(plan);

  const problems = useMemo(
    () =>
      draft.sections
        .filter((s) => s.assignments.filter((a) => a.role === "melody" || a.staff_roles?.includes("melody")).length !== 1)
        .map((s) => `${s.label}: 멜로디 담당은 정확히 하나여야 합니다`),
    [draft],
  );

  function setRole(si: number, pid: string, role: string) {
    setDraft((d) => {
      const n = structuredClone(d);
      const a = n.sections[si]!.assignments.find((x) => x.part_id === pid)!;
      a.role = role;
      a.pattern = DEFAULT_PATTERN[role] ?? "original";
      const kb = parts[Number(pid)]?.is_keyboard;
      a.staff_roles = kb && role !== "rest" ? [role === "bass" ? "harmony_pad" : role, KEYBOARD_LH[role] ?? "harmony_pad"] : null;
      return n;
    });
  }

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[36rem] border-collapse text-sm" data-testid="plan-editor">
          <thead>
            <tr className="text-left text-xs text-ink-400">
              <th className="px-2 py-1.5 font-normal">파트</th>
              {draft.sections.map((s) => (
                <th key={s.section_index} className="px-2 py-1.5 font-normal" title={s.intent}>
                  {s.label} <span className="text-ink-500">{s.dynamics}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {parts.map((p, pi) => (
              <tr key={pi} className="border-t border-ink-800">
                <td className="whitespace-nowrap px-2 py-1.5">{p.label}</td>
                {draft.sections.map((s, si) => {
                  const a = s.assignments.find((x) => x.part_id === String(pi));
                  if (!a) return <td key={si} className="px-2 text-ink-500">—</td>;
                  const changed = plan.sections[si]?.assignments.find((x) => x.part_id === String(pi))?.role !== a.role;
                  return (
                    <td key={si} className="px-1 py-1">
                      <select value={a.role} onChange={(e) => setRole(si, String(pi), e.target.value)}
                        aria-label={`${p.label} ${s.label} 역할`} title={`패턴: ${a.pattern}${a.staff_roles ? ` · 오른손/왼손: ${a.staff_roles.join("/")}` : ""}`}
                        className={`w-full rounded border bg-ink-950 px-1.5 py-1 text-xs ${changed ? "border-accent-400" : "border-ink-700"}`}>
                        {Object.entries(PLAN_ROLE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                      </select>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {problems.length > 0 && (
        <ul className="space-y-1 text-xs text-amber-300">
          {problems.map((m) => <li key={m} className="flex items-center gap-1.5"><AlertTriangle className="size-3.5" /> {m}</li>)}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => onRun(draft)} disabled={busy || problems.length > 0 || !dirty} data-testid="plan-rerun">
          <Play className="size-4" /> 이 역할 배분으로 다시 편곡
        </Button>
        {dirty && <Button variant="ghost" onClick={() => setDraft(structuredClone(plan))} disabled={busy}>변경 취소</Button>}
        {edited && (
          <Button variant="ghost" onClick={onReset} disabled={busy}><RotateCcw className="size-4" /> 자동 계획으로 되돌리기</Button>
        )}
        <p className="text-xs text-ink-400">역할을 바꾸면 해당 역할의 기본 패턴이 적용됩니다. 음표는 엔진이 다시 생성하고 검증합니다.</p>
      </div>
    </div>
  );
}
