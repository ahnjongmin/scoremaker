# scoremaker — AI Orchestrator

음원(또는 MIDI/MusicXML)을 분석해 사용자가 지정한 편성에 맞게 자동 편곡하고, 파트보·총보·MIDI·MusicXML·PDF·렌더링 음원을 생성하는 웹서비스.

**현재 상태: Phase 3 (편곡 엔진) 구현 — 오너 검토 대기.**

- **음악 분석 = 실제 모델** (Phase 2): 전처리 → Demucs 음원 분리 → Basic Pitch / CREPE / pYIN / 피아노 채보 → 템포·비트·박자·키·코드·구조 → Musical IR. 모든 값에 신뢰도(보정되지 않은 상대 지표)와 오류/저하(degraded) 기록. 정확도는 [평가 보고서](docs/EVAL_REPORT_PHASE2.md) 참조 — 항목별로 편차가 크며 완벽하지 않습니다.
- **편곡 = 실제 엔진** (Phase 3): 분석 IR → 마디 격자 정렬 → **규칙 기반 편곡 계획**(`plan_source=rules`, LLM 미사용 — D-006) → 음 생성(옥타브 DP, 화성 보이싱 Viterbi, 반주 패턴, 대선율) → 검증·자동 수정 → 후보 비교 → MusicXML·MIDI·IR·리포트. 원곡 보존 / 재편곡 두 모드, 편성·음역·난이도·역할 고정·쉼 제약 반영, 원곡 대비 비교 지표와 음표별 변경 이력, 결과 화면에서 역할 수정 후 재편곡. 평가: [EVAL_REPORT_PHASE3](docs/EVAL_REPORT_PHASE3.md). ⚠️ **음악적 품질은 청취 평가로 검증되지 않았습니다.**
- 분석 결과가 없는 프로젝트(또는 MIDI/MusicXML 업로드)의 편곡은 개발 모드에서 MOCK 파이프라인으로 처리되며 `MOCK` / `is_test_data` 표시가 붙습니다(운영 모드에서는 `NO_ANALYSIS` 오류).

## 빠른 실행 (Docker)

```bash
docker compose up --build
```

→ http://localhost:3000 (API 문서: http://localhost:8000/api/v1/docs)

구성: `postgres` · `redis` · `migrate`(alembic upgrade head, 1회 실행) · `api`(FastAPI) · `worker`(Celery, 편곡 큐 `pipeline`) · `worker-ml`(Celery, 분석 큐 `analysis`; torch CPU·Demucs 등과 모델 가중치 내장, 이미지 약 3.9 GB(비압축), 첫 빌드 10분+) · `web`(Next.js standalone). 분석 없이 가볍게 띄우려면 `docker compose up --build --scale worker-ml=0` (분석 작업은 대기 상태로 남음). 업로드/결과 파일은 `storage` 볼륨에 저장됩니다. 전부 지우려면 `docker compose down -v`.

## 로컬 개발 실행 (Docker 없이)

필요: Python 3.12+ & [uv](https://docs.astral.sh/uv/), Node 22+, PostgreSQL 16, Redis 7.

```bash
uv sync --all-packages --extra audio    # Python 워크스페이스 + 분석 모델(torch CPU, demucs, basic-pitch, …) ※ ffmpeg 필요
cd apps/api && cp .env.example .env       # 필요 시 값 수정
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

```bash
cd apps/api && uv run celery -A app.worker.celery_app worker -Q pipeline,analysis -c 1 --loglevel=info   # 분석은 CPU 전부 사용 → 동시성 1
```

```bash
cd apps/web && npm ci && npm run dev      # http://localhost:3000 (/api/* 는 :8000 으로 프록시)
```

## 테스트

```bash
uv run ruff check . && uv run mypy packages/orchestrator_core/src apps/api/app
cd packages/orchestrator_core && uv run pytest          # 도메인 라이브러리 + 오디오 분석 + 편곡 엔진 (57; 실제 모델 테스트 포함, ML 미설치 시 skip)
cd apps/api && uv run pytest                             # API (54, SQLite; 실제 모델 분석 1건, 편곡 엔진 통합 4건 포함)
cd apps/api && TEST_DATABASE_URL=postgresql+psycopg://scoremaker:scoremaker@localhost:5432/scoremaker_test uv run pytest   # API on PostgreSQL + Alembic 검증
cd apps/web && npm run typecheck && npm run build
cd apps/web && npm run test:e2e                          # Playwright, 스택(분석 워커 포함)이 :3000 에서 실행 중이어야 함
```

## 분석 정확도 평가 (Phase 2)

```bash
sudo apt-get install -y fluidsynth fluid-soundfont-gm      # 합성 평가셋 렌더링용
uv sync --all-packages --extra audio --extra eval
cd eval && uv run python -m scoremaker_eval.run --data ../var/eval-data --out ../var/eval-runs          # 데이터셋 자동 다운로드(부분 range 읽기) + 평가, 약 1.5–2시간(4 vCPU)
cd eval && uv run python -m scoremaker_eval.report --runs ../var/eval-runs --out ../docs/eval           # 표 생성
```
결과: [docs/EVAL_REPORT_PHASE2.md](docs/EVAL_REPORT_PHASE2.md), 원자료 표 `docs/eval/phase2-tables.md`, `docs/eval/phase2-results.json`.

## 편곡 엔진 평가 (Phase 3)

위 Phase 2 평가 결과(`var/eval-runs`)와 합성 정답셋(`var/eval-data/synthetic`)이 필요합니다. 약 2분(CPU 1코어).

```bash
cd eval && uv run python -m scoremaker_eval.arrange_eval --runs ../var/eval-runs --data ../var/eval-data --out ../var/eval-arrange --report ../docs/EVAL_REPORT_PHASE3_DATA.md
```
결과: [docs/EVAL_REPORT_PHASE3.md](docs/EVAL_REPORT_PHASE3.md)(해설), `docs/EVAL_REPORT_PHASE3_DATA.md`(자동 생성 표), 샘플 MusicXML `var/eval-arrange/*.musicxml`.
```

## 저장소 구조

```
apps/api/                     FastAPI + Celery worker, Alembic 마이그레이션, 테스트
apps/web/                     Next.js (App Router) 프론트엔드, Playwright E2E
packages/orchestrator_core/   악기 DB(YAML), 파이프라인 인터페이스, MOCK 편곡 파이프라인, MusicXML/MIDI 내보내기,
                              audio/ (Phase 2 분석: 전처리·분리·채보·리듬·화성·구조), ir/ (Musical IR v1 모델)
eval/                         분석 정확도 평가 하네스 (데이터셋 로더, 합성 정답셋, mir_eval 지표, 보고서)
infra/docker/                 Dockerfile.api (api·worker 공용), Dockerfile.worker-ml (분석 워커), Dockerfile.web
docs/                         설계 문서
```

## 설계 문서

| # | 문서 | 내용 |
|---|---|---|
| 1 | [PRD](docs/PRD.md) | 제품 요구사항, 정직한 전제, 기능/비기능 요구, 성공 지표 |
| 2 | [ARCHITECTURE](docs/ARCHITECTURE.md) | 시스템 구조, 기술 스택 결정, 모노레포, 어댑터, 편곡/검증 엔진 구조, ADR |
| 3 | [DATABASE_SCHEMA](docs/DATABASE_SCHEMA.md) | PostgreSQL DDL, RLS, 스토리지 정책 |
| 4 | [MUSICAL_IR_SCHEMA](docs/MUSICAL_IR_SCHEMA.md) | Musical IR v1 타입, 신뢰도 모델, 불변식, 변환 매핑 |
| 5 | [INSTRUMENT_DATABASE](docs/INSTRUMENT_DATABASE.md) | 악기 프로파일 스키마, 5종 악기 값, 검증 규칙 카탈로그 |
| 6 | [AI_PIPELINE](docs/AI_PIPELINE.md) | 기술 현실 평가, 모델 비교, 라우팅, 편곡 알고리즘, 비용/GPU, 라이선스 |
| 7 | [API_SPEC](docs/API_SPEC.md) | REST API v1 |
| 8 | [DEVELOPMENT_ROADMAP](docs/DEVELOPMENT_ROADMAP.md) | Phase 0–10, 종료 기준, 순서 조정 제안 |
| 9 | [TEST_PLAN](docs/TEST_PLAN.md) | 소프트웨어/AI 정확도/음악 품질 테스트, 평가셋 |
| 10 | [RISK_REGISTER](docs/RISK_REGISTER.md) | 리스크 목록, 불가능·저정확도 항목과 대안 |
| — | [DECISIONS](docs/DECISIONS.md) | 오너 결정 기록 (다른 문서보다 우선) |
