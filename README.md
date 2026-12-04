# scoremaker — AI Orchestrator

음원(또는 MIDI/MusicXML)을 분석해 사용자가 지정한 편성에 맞게 자동 편곡하고, 파트보·총보·MIDI·MusicXML·PDF·렌더링 음원을 생성하는 웹서비스.

**현재 상태: Phase 0 (요구사항·아키텍처 설계) — 아직 코드 없음, 오너 검토 대기.**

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
