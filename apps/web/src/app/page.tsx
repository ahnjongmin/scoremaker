import { ArrowRight, AudioLines, FileMusic, ListChecks, ShieldCheck, SlidersHorizontal, Users } from "lucide-react";
import Link from "next/link";
import { Logo } from "@/components/AppShell";

const TRACKS = [
  { name: "Flute", role: "대선율", color: "bg-sky-400", blocks: [[8, 18], [30, 22], [60, 30]] },
  { name: "Violin I", role: "멜로디", color: "bg-accent-400", blocks: [[2, 26], [32, 30], [66, 30]] },
  { name: "Viola", role: "내성", color: "bg-violet-400", blocks: [[2, 44], [50, 46]] },
  { name: "Cello", role: "베이스", color: "bg-emerald-400", blocks: [[2, 22], [26, 22], [50, 22], [74, 22]] },
  { name: "Piano", role: "화성", color: "bg-rose-400", blocks: [[14, 32], [52, 44]] },
];

const FEATURES = [
  { icon: AudioLines, title: "음악 분석", desc: "템포·박자·조성·코드·멜로디·베이스를 추출하고 항목마다 신뢰도를 표시합니다." },
  { icon: Users, title: "우리 편성에 맞게", desc: "악기, 인원, 난이도, 음역, 주법, 역할까지 단원 실력에 맞춰 설정합니다." },
  { icon: SlidersHorizontal, title: "두 가지 편곡 모드", desc: "원곡을 그대로 옮기는 ‘원곡 보존’과 새롭게 다시 쓰는 ‘AI 재편곡’." },
  { icon: ListChecks, title: "연주 가능성 검증", desc: "음역, 동시음, 더블스톱, 손 뻗기, 호흡까지 독립된 검증 엔진이 확인합니다." },
  { icon: FileMusic, title: "바로 쓰는 결과물", desc: "총보·파트보 PDF, MusicXML, MIDI, 미리듣기 음원으로 내보냅니다." },
  { icon: ShieldCheck, title: "정직한 결과", desc: "정확도가 낮은 구간은 숨기지 않고 표시하며, 직접 교정할 수 있습니다." },
];

export default function Landing() {
  return (
    <div className="min-h-screen">
      <header className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
        <Logo />
        <nav className="flex items-center gap-2 text-sm">
          <Link href="/login" className="rounded-md px-3 py-2 text-ink-300 hover:text-ink-100">로그인</Link>
          <Link href="/register" className="rounded-md bg-accent-400 px-3 py-2 font-medium text-ink-950 hover:bg-accent-300">
            무료로 시작
          </Link>
        </nav>
      </header>

      <section className="mx-auto grid max-w-6xl items-center gap-12 px-4 pt-12 pb-20 sm:px-6 lg:grid-cols-2 lg:pt-20">
        <div>
          <p className="mb-4 inline-flex items-center gap-2 rounded-full border border-ink-700 bg-ink-900 px-3 py-1 text-xs text-ink-300">
            <span className="size-1.5 rounded-full bg-accent-400" /> 아마추어 앙상블을 위한 AI 편곡
          </p>
          <h1 className="text-4xl leading-tight font-semibold tracking-tight sm:text-5xl">
            좋아하는 곡을<br />
            <span className="text-accent-400">우리 편성의 악보</span>로.
          </h1>
          <p className="mt-5 max-w-lg text-lg text-ink-300">
            음원이나 MIDI를 올리고 악기 구성을 고르면, 원곡을 분석해 각 단원이 실제로 연주할 수 있는 파트보와 총보를 만들어 드립니다.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link href="/register" className="inline-flex h-12 items-center gap-2 rounded-md bg-accent-400 px-6 font-medium text-ink-950 hover:bg-accent-300">
              프로젝트 시작하기 <ArrowRight className="size-4" />
            </Link>
            <Link href="/login" className="inline-flex h-12 items-center rounded-md border border-ink-700 px-6 text-ink-100 hover:bg-ink-850">
              로그인
            </Link>
          </div>
          <p className="mt-6 text-xs text-ink-400">MP3 · WAV · FLAC · MIDI · MusicXML 지원 · 바이올린 · 비올라 · 첼로 · 플루트 · 피아노</p>
        </div>

        <div className="rounded-xl border border-ink-800 bg-ink-900 shadow-2xl shadow-black/40" aria-hidden>
          <div className="flex items-center justify-between border-b border-ink-800 px-4 py-2.5 text-xs text-ink-400">
            <span className="font-mono">arrangement.musicxml</span>
            <span className="font-mono">♩ = 92 · 4/4 · E♭ major</span>
          </div>
          <div className="relative space-y-2 p-4">
            <div className="absolute inset-y-4 left-[calc(6.5rem+38%)] w-px bg-accent-400/70" />
            {TRACKS.map((t) => (
              <div key={t.name} className="flex items-center gap-3">
                <div className="w-24 shrink-0">
                  <p className="text-xs font-medium">{t.name}</p>
                  <p className="text-[10px] text-ink-400">{t.role}</p>
                </div>
                <div className="relative h-8 flex-1 rounded bg-ink-950">
                  {t.blocks.map(([l, w], i) => (
                    <div key={i} className={`absolute inset-y-1 rounded-sm ${t.color} opacity-80`} style={{ left: `${l}%`, width: `${w}%` }} />
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="border-t border-ink-800 bg-ink-900/50">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
          <h2 className="text-2xl font-semibold tracking-tight">분석 → 편곡 → 검증 → 악보</h2>
          <p className="mt-2 text-ink-400">단순한 음원-MIDI 변환이 아니라, 원곡을 이해하고 연주 가능하게 재구성합니다.</p>
          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map(({ icon: Icon, title, desc }) => (
              <div key={title} className="rounded-xl border border-ink-800 bg-ink-900 p-5">
                <Icon className="size-5 text-accent-400" aria-hidden />
                <h3 className="mt-3 font-medium">{title}</h3>
                <p className="mt-1.5 text-sm text-ink-400">{desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
        <div className="rounded-xl border border-ink-800 bg-ink-900 p-6 sm:p-8">
          <h2 className="text-lg font-semibold">현재 개발 상태</h2>
          <p className="mt-2 max-w-3xl text-sm text-ink-400">
            서비스 기반(업로드·편성 설정·편곡 설정·작업 처리)이 동작합니다. 음악 분석 AI 모델은 아직 연결되지 않아,
            처리 결과는 <strong className="text-amber-300">테스트 데이터(MOCK)</strong>로 명확히 표시됩니다. 여러 악기가 섞인 음원의
            모든 음표를 완벽하게 채보하는 기술은 아직 없기 때문에, 실제 서비스에서도 신뢰도를 함께 보여드리고 직접 교정할 수 있게 합니다.
          </p>
        </div>
      </section>

      <footer className="border-t border-ink-800 py-8 text-center text-xs text-ink-400">© 2026 AI Orchestrator</footer>
    </div>
  );
}
