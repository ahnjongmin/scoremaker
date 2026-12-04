# ARCHITECTURE — AI Orchestrator

> 상태: Phase 0 초안 v0.1 · 2026-12-04

---

## 1. 아키텍처 원칙

1. **IR 중심(IR-centric)**: 모든 모듈은 Musical IR(MUSICAL_IR_SCHEMA.md)을 입력/출력으로 주고받는다. MIDI·MusicXML은 IR의 *내보내기 형식*일 뿐 내부 저장 형식이 아니다.
2. **Adapter 격리**: 모든 AI 모델·외부 도구는 `Protocol` 인터페이스 뒤에 숨긴다. 모델 교체 = 어댑터 1개 교체.
3. **분석과 편곡의 분리**: 분석(무거움, GPU, 1회) ↔ 편곡(가벼움, CPU, 여러 번). 분석 결과는 불변(immutable) 스냅샷으로 저장되고 여러 편곡이 이를 참조한다.
4. **판단(LLM)과 실행(알고리즘)의 분리**: LLM → `ArrangementPlan`(JSON) → 결정론적 엔진 → 음표.
5. **생성과 검증의 분리**: Validation Engine은 편곡 엔진 코드를 import하지 않는다(독립 구현, 같은 Instrument DB만 공유).
6. **정직한 상태 표시**: 모든 산출물에 `execution_mode ∈ {production, mock, fallback}`이 붙고 UI가 이를 렌더링한다.
7. **비동기 + 멱등**: 무거운 작업은 Celery 태스크, 각 단계는 입력 해시 기반으로 캐시·재시도 가능.

## 2. 시스템 컨텍스트

```
 ┌──────────┐   HTTPS    ┌───────────────┐   REST/JSON   ┌──────────────────┐
 │ Browser  │──────────▶│ Next.js (web) │──────────────▶│ FastAPI (api)    │
 │ (OSMD,   │◀── SSE ────│ SSR + BFF     │◀──────────────│ auth, validation │
 │ Tone.js) │            └───────────────┘               └───┬──────┬───────┘
 └────┬─────┘                                                │      │
      │ presigned upload/download                            │enqueue│SQL
      ▼                                                      ▼      ▼
 ┌──────────────────┐                              ┌─────────┐  ┌────────────┐
 │ Object Storage   │◀─────────────────────────────│ Redis   │  │ PostgreSQL │
 │ (Supabase Storage│      read/write artifacts    │ broker  │  │ (Supabase) │
 │  or S3/MinIO)    │                              └────┬────┘  └────────────┘
 └──────────────────┘                                   │
          ▲                    ┌────────────────────────┼─────────────────────┐
          │                    ▼                        ▼                     ▼
          │        ┌───────────────────┐   ┌──────────────────────┐  ┌────────────────┐
          └────────│ worker-gpu        │   │ worker-cpu           │  │ worker-render  │
                   │ queue: analysis.  │   │ queue: arrange,      │  │ queue: render  │
                   │ gpu (Demucs,      │   │ validate, analysis.  │  │ (Verovio PDF,  │
                   │ transcription)    │   │ cpu (beats,key,chord)│  │ FluidSynth)    │
                   └───────────────────┘   └──────────┬───────────┘  └────────────────┘
                                                      │ HTTPS (optional, approved)
                                                      ▼
                                              ┌───────────────┐
                                              │ LLM provider  │
                                              │ (Claude API)  │
                                              └───────────────┘
```

## 3. 기술 스택 결정 (검토 결과)

| 영역 | 선택 | 대안 | 결정 근거 / 주의 |
|---|---|---|---|
| Frontend | **Next.js 15 (App Router) + TypeScript + Tailwind** | Vite SPA | SSR로 마케팅/SEO, BFF로 토큰 은닉. MIT. |
| 악보 표시 | **OpenSheetMusicDisplay** (BSD-3) | Verovio WASM(LGPL-3), VexFlow | MusicXML 직접 렌더, 커서 API. 대형 총보 성능은 Verovio보다 낮음 → 총보 50마디 이상은 페이지네이션. |
| 브라우저 재생 | **Tone.js**(MIT) + 샘플(SoundFont→ogg 변환) | MIDI.js | 정확한 스케줄링, 커서 동기화 |
| API | **FastAPI** (MIT) + Pydantic v2 | Django | 타입 기반 스키마 → OpenAPI 자동 생성, IR 모델과 공유 |
| 작업 큐 | **Celery 5 + Redis** | RQ, Dramatiq, Arq | 큐 라우팅(gpu/cpu/render), 재시도, chord/chain 지원. Redis 7.4+는 RSALv2/SSPL(8.x는 AGPLv3 옵션) → 내부 인프라 사용은 문제 없으나 **Valkey**(BSD)로 대체 가능하도록 설정만 의존 |
| DB | **PostgreSQL 16** (Supabase 호환) | — | JSONB로 설정/메타데이터, RLS. 로컬은 순수 Postgres 컨테이너, Supabase는 배포 옵션 |
| 오브젝트 스토리지 | **S3 호환 API** (로컬 MinIO / 배포 Supabase Storage 또는 S3/R2) | — | 대용량 음원·스템·IR은 DB가 아니라 스토리지. MinIO 서버는 AGPLv3이므로 **로컬 개발 전용**, 프로덕션은 관리형 S3 호환 서비스 |
| Auth | **자체 JWT 인증**(Argon2id + HS256 JWT, httpOnly 쿠키) — D-007 | Supabase Auth | 무료·로컬 완결, 검증부 교체 가능 |
| ML 런타임 | **PyTorch 2.x** (BSD) | ONNX Runtime(MIT) | 추론 최적화 시 ONNX 내보내기 고려 |
| Source separation | **Demucs v4 (htdemucs / htdemucs_ft)** MIT | BS-RoFormer/MelBand-RoFormer(커뮤니티 가중치, 라이선스 개별 확인) | AI_PIPELINE §3 |
| 다성 채보 | **Basic Pitch** (Apache-2.0) | MT3/YourMT3(검토), 피아노 전용 모델 | AI_PIPELINE §4 |
| 피아노 채보 | **ByteDance piano_transcription (Kong et al.)** Apache-2.0 코드 | Onsets&Frames | 학습 데이터 MAESTRO(CC BY-NC-SA) → 법무 검토 |
| 단선율 피치 | **torchcrepe** (MIT) | PESTO, RMVPE | 보컬/플루트 멜로디 |
| 비트/템포 | **Beat This!** (CPJKU, MIT 코드) + librosa 폴백 | madmom(모델 CC BY-NC-SA → **프로덕션 제외**) | |
| 키/코드 | **자체 구현**: CQT 크로마(librosa) + 템플릿/HMM(Viterbi) → 이후 자체 학습 모델 | Essentia(**AGPL** → 제외), Chordino(GPL Vamp → 프로세스 분리 시에만) | 라이선스 클린 경로 확보 |
| 음악 처리 | **music21**(BSD-3) for MusicXML 입출력·철자(spelling) 보조, **pretty_midi/mido**(MIT) for MIDI | partitura(Apache-2.0) | music21은 무겁기 때문에 내보내기 경계에서만 사용 |
| 최적화 | **OR-Tools CP-SAT** (Apache-2.0) + 자체 DP(Viterbi) | PuLP | 성부 배분/보이싱 최적화 |
| PDF 사보 | **Verovio** (LGPL-3, Python 바인딩) → SVG → PDF(cairosvg/rsvg) | MuseScore CLI(GPL-3, 별도 프로세스·컨테이너), LilyPond(GPL) | 별도 프로세스로 호출해 라이선스 결합 회피. 품질 부족 시 MuseScore CLI 컨테이너를 대안 렌더러로 |
| 오디오 렌더 | **FluidSynth**(LGPL-2.1, CLI/라이브러리 동적링크) + **MuseScore_General.sf3**(MIT) | Sonatina Symphonic Orchestra | 현악 사실감은 제한적. 상용 샘플은 비용 → 승인 후 |
| 오디오 I/O | ffmpeg(LGPL 빌드 사용, GPL 컴포넌트 비활성), soundfile(BSD) | | |
| LLM | **사용 안 함 (D-006)** | 결정론적 규칙 전략 엔진 | StrategyAdapter 인터페이스만 유지 |
| 컨테이너 | Docker / docker compose, 배포 시 GPU 노드풀 | | |

## 4. 모노레포 구조

```
scoremaker/
├── apps/
│   ├── web/                    # Next.js
│   │   ├── app/                # routes: /, /projects, /projects/[id]/{analysis,ensemble,arrangements/[aid]}
│   │   ├── components/score/   # OSMD wrapper, playback cursor, issue overlay
│   │   ├── lib/api/            # OpenAPI 생성 클라이언트 (openapi-typescript)
│   │   └── lib/ir/             # IR 타입(생성), 경량 조작 유틸
│   └── api/                    # FastAPI
│       ├── app/routers/        # projects, uploads, analyses, instruments, ensembles, arrangements, exports, jobs
│       ├── app/services/
│       ├── app/db/             # SQLAlchemy 2.0 models + Alembic
│       └── app/security/
├── packages/
│   ├── orchestrator_core/      # 순수 파이썬 도메인 라이브러리 (웹 프레임워크 의존 없음)
│   │   ├── ir/                 # Pydantic IR 모델, 버전 마이그레이션, 직렬화
│   │   ├── instruments/        # Instrument DB 로더, 프로파일 해석
│   │   ├── analysis/           # 파이프라인 오케스트레이션 + adapters/
│   │   │   └── adapters/       # separation/, transcription/, beat/, key/, chord/, melody/ (각 mock_ / prod_)
│   │   ├── quantize/           # 연주시간→기보시간 변환
│   │   ├── arrange/
│   │   │   ├── common/         # 역할 모델, 화성 분석, 음역 매핑 유틸
│   │   │   ├── preservation/   # Mode A 정책
│   │   │   ├── rearrangement/  # Mode B 정책 (텍스처 생성기, 대선율 생성기)
│   │   │   ├── optimizer/      # CP-SAT / DP 음 배분
│   │   │   └── strategy/       # LLM 어댑터 + 결정론적 전략
│   │   ├── validate/           # Validation Engine (arrange/ import 금지 — import-linter로 강제)
│   │   └── export/             # musicxml/, midi/, pdf/, audio/
│   └── schemas/                # JSON Schema (IR, ArrangementPlan) — TS 타입 생성 원천
├── workers/                    # Celery app, task 정의, 큐 라우팅
├── models/                     # 모델 가중치 매니페스트(manifest.yaml: url, sha256, license) — 가중치 자체는 git 제외
├── infra/
│   ├── docker/                 # Dockerfile.api, Dockerfile.worker-cpu, Dockerfile.worker-gpu(CUDA), Dockerfile.render
│   ├── compose.yaml            # postgres, redis, minio, api, web, workers
│   └── k8s/ (Phase 10)
├── eval/                       # 평가셋 매니페스트, mir_eval 스크립트, 리포트
└── docs/
```

`orchestrator_core`를 웹과 분리하는 이유: 파이프라인을 CLI/노트북/테스트에서 단독 실행 가능하게 하고, 평가(eval) 코드가 프로덕션 코드와 동일 경로를 타도록 하기 위함.

## 5. 핵심 컴포넌트

### 5.1 Analysis Pipeline (AI_PIPELINE.md 상세)

```
AudioAsset ─▶ Preprocess(ffmpeg→44.1k/stereo, loudness norm) ─▶ InputClassifier
           ─▶ Separation(Demucs) ─▶ ┬─ Beat/Tempo/Downbeat  (mix)
                                     ├─ Key / Chord          (mix + harmonic stems)
                                     ├─ Melody               (vocals stem → CREPE | other → salience)
                                     ├─ Bass                 (bass stem → mono pitch)
                                     ├─ Polyphonic notes     (stem별 Basic Pitch / piano model)
                                     └─ Structure            (SSM 기반 섹션)
           ─▶ Fusion & Confidence ─▶ Quantization(연주→기보) ─▶ AnalysisIR (immutable snapshot)
```

### 5.2 Adapter 인터페이스 (요지)

```python
class ModelAdapter(Protocol):
    name: str                 # "demucs.htdemucs_ft"
    version: str              # "4.0.1+weights:sha256:…"
    execution_mode: Literal["production", "mock"]
    license_id: str           # models/manifest.yaml 키
    resources: ResourceSpec   # gpu_mem_mb, cpu_threads, est_rtf
    def health(self) -> HealthStatus: ...

class SeparationAdapter(ModelAdapter, Protocol):
    def separate(self, audio: AudioRef, stems: list[StemKind]) -> SeparationResult: ...

class TranscriptionAdapter(ModelAdapter, Protocol):
    def transcribe(self, audio: AudioRef, hint: TranscriptionHint) -> list[NoteEvent]: ...
```

- 어댑터 등록은 `registry.yaml` + entry point. 설정 `ANALYSIS_PROFILE=production|dev-mock`.
- **안전장치**: `APP_ENV=production`에서 `execution_mode="mock"` 어댑터가 로드되면 부팅 실패(fail-fast). 개발 환경에서 mock 결과는 IR `provenance.execution_mode="mock"` 으로 저장되고 UI에 배지 표시.
- 부분 폴백(예: GPU 불가 → CPU Demucs)은 `execution_mode="production"` 유지하되 `degraded=true` 기록. 모델 자체 대체(예: 피아노 모델 실패 → Basic Pitch)는 `fallback_from` 기록.

### 5.3 Arrangement Engine

```
AnalysisIR + EnsembleSpec + ArrangementSettings
   │
   ├─▶ Strategy Layer  ──(optional LLM)──▶ ArrangementPlan (JSON Schema 검증)
   │       └ 결정론적 기본 전략(rule-based) 항상 실행 → LLM 결과와 병합/검증
   │
   ├─▶ Policy (Mode A: PreservationPolicy | Mode B: RearrangementPolicy)
   │       ├ Material extraction: 멜로디/베이스/화성/리듬 레이어
   │       ├ Role assignment (섹션×악기 → role)
   │       ├ Texture generation (Mode B: 패턴 라이브러리 + 대선율 생성)
   │       └ Note allocation (Optimizer: CP-SAT/DP, 비용함수)
   │
   ├─▶ Idiom pass (악기별 주법·기보 정리: 활, 슬러, 호흡, 페달, 핑거링 힌트)
   └─▶ ScoreIR (arranged) ─▶ Validation Engine ─▶ (auto-fix loop ≤ 3) ─▶ Export
```

Mode A와 Mode B의 분리는 **Policy 객체**로 구현한다. 두 정책은 동일한 `ArrangementContext`(분석 IR, 편성, 설정)를 받고, 공통 Optimizer/Idiom pass를 사용하지만 다음이 다르다.

| 단계 | Mode A Preservation | Mode B Re-arrangement |
|---|---|---|
| 입력 재료 | 채보된 **모든** 음표(레이어별) | 멜로디·베이스·코드·리듬·구조 **골격** |
| 역할 배정 | 원곡 레이어 → 악기 매핑(음역 적합도 최대화) | 섹션별 텍스처 계획(LLM/규칙) |
| 새 음표 생성 | 금지(옥타브 이동·분할·생략·보이싱 재배치만 허용) | 허용(보이싱, 반주 패턴, 대선율, 필인) |
| 리듬 | 원곡 리듬 유지(난이도에 따른 단순화만 옵션) | 스타일 패턴 적용 |
| 유사도 파라미터 | 고정(=100) | 0~100: 멜로디 보존율, 화성 대체 허용도, 텍스처 자유도에 매핑 |
| 비용함수 가중치 | 원음 보존 손실 ↑↑ | 성부진행·관용구 점수 ↑↑ |

### 5.4 Validation Engine
독립 패키지. 규칙은 `Rule` 플러그인(id, severity, applies_to, check(score, instrument_db) → issues, optional fix()). 상세는 TEST_PLAN 및 INSTRUMENT_DATABASE §6.

### 5.5 Export
`ScoreIR → MusicXML`은 자체 라이터(정확한 제어) + music21로 라운드트립 테스트. `MusicXML → PDF`는 Verovio 렌더 워커. `ScoreIR → MIDI`는 pretty_midi. `MIDI → audio`는 FluidSynth.

## 6. 데이터 흐름 & 저장

| 산출물 | 저장 위치 | 형식 | 불변성 |
|---|---|---|---|
| 원본 음원 | storage `raw/{project}/{asset}.{ext}` | 원본 | 불변, 보존기간 후 삭제 |
| 정규화 음원 | `work/{asset}/norm.flac` | FLAC 44.1k | 캐시(재생성 가능) |
| 스템 | `work/{asset}/stems/{model}/{stem}.flac` | FLAC | 캐시 |
| Raw 모델 출력 | `work/{analysis}/raw/{adapter}.json` | JSON | 불변(디버깅·재융합용) |
| AnalysisIR | `ir/{analysis}/v{n}.ir.json.zst` + DB 메타 | IR JSON(zstd) | 스냅샷 불변, 사용자 교정 시 새 버전 |
| ArrangedScoreIR | `ir/{arrangement}/v{n}.ir.json.zst` | IR JSON | 버전별 불변 |
| Exports | `exports/{arrangement}/v{n}/…` | xml/mid/pdf/mp3 | 불변 |

## 7. 작업 오케스트레이션

- Celery canvas: `chain(preprocess, separate, group(beats, key_chord, melody, bass, poly), fuse, quantize, persist)`.
- 각 태스크 입력 해시 = (입력 파일 sha256, 어댑터 version, 파라미터) → 결과 캐시 키. 재실행 시 캐시 히트.
- 진행률: 태스크가 `job_steps` 테이블 업데이트 + Redis pub/sub → API SSE `/jobs/{id}/events`.
- 타임아웃: 단계별 soft/hard time limit. 실패 시 2회 재시도(지수 백오프), 이후 `failed` + 사용자 메시지.
- 동시성 제어: 사용자당 동시 분석 1건(쿼터), GPU 워커는 `worker_concurrency=1`, `prefetch_multiplier=1`.

## 8. 보안 아키텍처

- 인증: Supabase JWT(RS256/ES256) → API에서 JWKS 검증. 서비스 간 호출은 내부 네트워크 + 서비스 토큰.
- 인가: 모든 리소스 `owner_id` 검사(API 레이어) + Postgres RLS(이중 방어).
- 업로드: presigned PUT(짧은 TTL, content-length 제한), 업로드 후 서버 검증 전까지 `quarantine` 상태. ffmpeg는 리소스 제한된 샌드박스 컨테이너에서 실행(디코더 취약점 대비, `-protocol_whitelist file`).
- MusicXML/MIDI 업로드 파싱: XML 엔티티 확장 비활성(defusedxml), 크기/요소 수 제한(zip bomb 방지, .mxl).
- LLM 프롬프트 인젝션: 사용자 자연어 제약은 LLM이 **구조화 제약 JSON으로 파싱만** 하며, 출력은 스키마 검증 후 허용 범위 내에서만 반영. LLM에 시스템 비밀·타 사용자 데이터 전달 금지.
- 비밀: `.env`(로컬), 배포 시 시크릿 매니저. 저장소 커밋 금지(pre-commit gitleaks).
- 레이트 리밋: API Gateway/미들웨어(slowapi) + 쿼터.

## 9. 확장성 & GPU

- GPU 워커는 수평 확장(큐 길이 기반 오토스케일, KEDA 등 — Phase 10).
- 모델 가중치는 이미지에 굽지 않고 볼륨/캐시에 다운로드(매니페스트의 sha256 검증).
- CPU-only 모드 지원: 개발·저비용 배포용. 속도 저하만 있고 기능 동일.
- 처리 비용 추정은 AI_PIPELINE §8.

## 10. 관측성

- 로그: structlog JSON, `request_id`/`job_id`/`project_id` 상관 ID.
- 메트릭: Prometheus(셀프호스트) — 단계별 소요시간, 큐 길이, GPU 메모리, 실패율, 모델별 평균 confidence.
- 품질 모니터링: 사용자 교정 이벤트(어떤 분석 항목이 얼마나 고쳐지는가)를 익명 집계 → 모델 개선 우선순위.

## 11. 주요 아키텍처 결정 기록(ADR 요약)

| ADR | 결정 | 상태 |
|---|---|---|
| ADR-001 | 내부 표현은 자체 Musical IR(JSON, Pydantic), MIDI/MusicXML은 export only | 제안 |
| ADR-002 | 기호 입력(MIDI/MusicXML)을 1급 경로로, 편곡 엔진은 기호 입력으로 먼저 개발·평가 | 제안 |
| ADR-003 | LLM은 ArrangementPlan만 출력, 결정론적 전략이 항상 백업 | 제안 |
| ADR-004 | Validation Engine은 편곡 코드와 독립(import 금지, 별도 테스트) | 제안 |
| ADR-005 | AGPL/GPL/비상업 모델은 프로덕션 프로세스에 링크 금지 (별도 프로세스·라이선스 검토 후만) | 제안 |
| ADR-006 | MT3는 MVP 프로덕션 경로에서 제외, 연구 트랙으로 평가 후 도입 결정 | 제안 |
| ADR-007 | Redis 호환 브로커 추상화(Valkey 대체 가능) | 제안 |

## 12. 배포 비용 설계 (D-005: 무료 우선, 곡당 2,000원 미만)

> 아래 무료 티어 조건·가격은 2026-12 시점 공급자 정책 확인이 필요하며 수시로 바뀐다. 실제 계정·리소스 생성은 오너 승인 후.

### 12.1 권장 구성 A — 완전 무료(CPU-only)
| 구성요소 | 서비스 | 비용 |
|---|---|---|
| VM (api, worker-cpu, redis, postgres, web) | Oracle Cloud Always Free Ampere A1 (ARM 4 OCPU / 24 GB RAM 범위) | 0원 |
| 오브젝트 스토리지 | Cloudflare R2 무료 구간(약 10 GB, egress 무료) 또는 VM 디스크 | 0원 |
| 웹 프론트 | 같은 VM(Next.js standalone) 또는 Cloudflare Pages | 0원 |
| 도메인/TLS | Cloudflare DNS + Let's Encrypt | 도메인비만 |
- 처리 성능: CPU-only 분석 4분 곡 ≈ 5~12분(ARM 4코어 추정, Phase 2 실측). 동시 1~2건 → 하루 약 100~250곡 처리 한계.
- 곡당 한계비용: **0원**. 대신 대기 시간이 길다.

### 12.2 권장 구성 B — 무료 + 서버리스 GPU 버스트 (곡당 과금)
| 구성요소 | 서비스 | 비용 |
|---|---|---|
| 기본 인프라 | 구성 A와 동일 | 0원 |
| GPU 분석 워커 | 사용 초 단위 과금 서버리스 GPU(Modal, RunPod Serverless 등, T4/L4급) | 곡당 GPU ≈ 60~150초(콜드스타트 포함) × 초당 약 $0.0003~0.0008 ≈ **$0.02~0.12 ≈ 30~170원** |
| 스토리지 | R2 (스템 7일 수명주기) | 곡당 수 원 미만 |
- 합계 곡당 **약 200원 미만**으로 상한(2,000원)의 1/10 수준. Modal 등은 월 무료 크레딧이 있어 초기 트래픽은 사실상 무료일 수 있음.
- 운영 정책: 대기열이 길거나 사용자가 "빠른 처리" 선택 시 GPU, 그 외 CPU.

### 12.3 피해야 할 것
- Vercel Hobby: 상업적 사용 불가 조건 → 유료 전환 시점에 문제. 자체 VM 또는 Cloudflare Pages 사용.
- Supabase 무료: 저장 1 GB·비활성 일시정지 → 음원 저장소로 부적합(DB 용도로만 고려).
- 상시 켜진 GPU 인스턴스: 유휴 비용이 곡당 원가를 상한 이상으로 끌어올림.

### 12.4 원가 모니터링
`usage_events`에 단계별 처리시간·실행 위치(cpu/gpu)를 기록하고, 곡당 원가 추정치를 관리자 대시보드에 표시. 곡당 추정 원가가 1,000원을 넘으면 알림(상한 2,000원의 50%).
