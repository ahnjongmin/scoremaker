# scoremaker — AI Orchestrator

음원(또는 MIDI/MusicXML)을 분석해 사용자가 지정한 편성에 맞게 자동 편곡하고, 파트보·총보·MIDI·MusicXML·PDF·렌더링 음원을 생성하는 웹서비스.

**현재 상태: Phase 1 (기반 구조·웹서비스) 완료 — 오너 검토 대기.**

> ⚠️ 현재 분석·편곡은 **MOCK 파이프라인**입니다. 업로드한 음원과 무관한 고정 테스트 악보(C장조 I–vi–IV–V)를 사용자 편성에 맞춰 배치할 뿐이며, UI·API·파일 모두에 `MOCK` / `is_test_data` 표시가 붙습니다. 실제 분석은 Phase 2부터 연결됩니다.

## 빠른 실행 (Docker)

```bash
docker compose up --build
```

→ http://localhost:3000 (API 문서: http://localhost:8000/api/v1/docs)

구성: `postgres` · `redis` · `migrate`(alembic upgrade head, 1회 실행) · `api`(FastAPI) · `worker`(Celery) · `web`(Next.js standalone). 업로드/결과 파일은 `storage` 볼륨에 저장됩니다. 전부 지우려면 `docker compose down -v`.

## 로컬 개발 실행 (Docker 없이)

필요: Python 3.12+ & [uv](https://docs.astral.sh/uv/), Node 22+, PostgreSQL 16, Redis 7.

```bash
uv sync                                   # Python 워크스페이스 (apps/api + packages/orchestrator_core)
cd apps/api && cp .env.example .env       # 필요 시 값 수정
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

```bash
cd apps/api && uv run celery -A app.worker.celery_app worker -Q pipeline -c 2 --loglevel=info
```

```bash
cd apps/web && npm ci && npm run dev      # http://localhost:3000 (/api/* 는 :8000 으로 프록시)
```

## 테스트

```bash
uv run ruff check . && uv run mypy packages/orchestrator_core/src apps/api/app
cd packages/orchestrator_core && uv run pytest          # 도메인 라이브러리 (20)
cd apps/api && uv run pytest                             # API (45, SQLite)
cd apps/api && TEST_DATABASE_URL=postgresql+psycopg://scoremaker:scoremaker@localhost:5432/scoremaker_test uv run pytest   # API on PostgreSQL + Alembic 검증
cd apps/web && npm run typecheck && npm run build
cd apps/web && npm run test:e2e                          # Playwright, 스택이 :3000 에서 실행 중이어야 함
```

## 저장소 구조

```
apps/api/                     FastAPI + Celery worker, Alembic 마이그레이션, 테스트
apps/web/                     Next.js (App Router) 프론트엔드, Playwright E2E
packages/orchestrator_core/   악기 DB(YAML), 파이프라인 인터페이스, MOCK 파이프라인, MusicXML/MIDI 내보내기
infra/docker/                 Dockerfile.api (api·worker 공용), Dockerfile.web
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
