import { FlaskConical } from "lucide-react";
import clsx from "clsx";

/** Mandatory label for anything produced by the mock pipeline (docs/ARCHITECTURE.md §5.2). */
export function MockBadge({ className }: { className?: string }) {
  return (
    <span
      data-testid="mock-badge"
      className={clsx(
        "inline-flex items-center gap-1 rounded border border-amber-500/60 bg-amber-500/15 px-1.5 py-0.5",
        "font-mono text-[10px] font-bold tracking-widest text-amber-300",
        className,
      )}
    >
      <FlaskConical className="size-3" aria-hidden /> MOCK
    </span>
  );
}

export function MockBanner({ compact = false }: { compact?: boolean }) {
  return (
    <div
      role="note"
      data-testid="mock-banner"
      className="mock-stripes flex items-start gap-3 rounded-lg border border-amber-500/50 px-4 py-3 text-sm text-amber-200"
    >
      <FlaskConical className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div>
        <p className="font-semibold">테스트 데이터 (MOCK) — 실제 AI 분석 결과가 아닙니다</p>
        {!compact && (
          <p className="mt-0.5 text-amber-200/80">
            이 프로젝트는 음악 분석을 실행하지 않아 개발용 테스트 파이프라인이 사용되었습니다. 아래 결과는 업로드한 음원과
            무관한 고정 테스트 악보(C장조 I–vi–IV–V)를 편성에 맞춰 배치한 것입니다. 분석을 실행한 뒤 다시 편곡하세요.
          </p>
        )}
      </div>
    </div>
  );
}
