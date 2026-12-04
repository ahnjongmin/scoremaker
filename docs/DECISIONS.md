# DECISIONS — 오너 결정 기록

> 각 결정은 다른 문서보다 우선한다. 문서 본문과 충돌하면 이 문서를 따른다.

## D-001 (2026-12-04) Phase 0 제안 승인
DEVELOPMENT_ROADMAP §0의 순서 조정, 기호 입력 1급 지원, Skeleton Preservation 하위 모드, MT3 MVP 제외(ADR-001~007) 모두 **승인**.

## D-002 타깃 시장: 아마추어 시장
- 1순위 페르소나: 아마추어 앙상블/실내악 연주자(PRD P2), 교회·행사 앙상블(P3), 아마추어 동호회 오케스트라.
- 교육(P1)은 2순위. 난이도 설정은 "아마추어 실력 편차"를 기준으로 기본값을 잡는다(기본 난이도 `intermediate`).
- 다국어: ko 우선, en 병행.

## D-003 우선 지원 오디오 장르: ① 팝/보컬곡, ② 합주곡
- 분석 파이프라인 개발 우선순위: `vocal_with_accomp` → `small_ensemble` → `large_ensemble`. 피아노 독주·단선율은 후순위(파이프라인 경로는 유지).
- **정직한 주의**: 합주곡은 기술적으로 가장 어려운 입력(AI_PIPELINE §2.1, RISK R-T1)이다. 합주곡 입력은 기본적으로 **Mode B 또는 Skeleton Preservation**을 추천하고, 전체 음표 보존(Mode A)은 신뢰도 경고와 함께 제공한다. 평가셋도 이 두 장르 중심으로 구성한다(TEST_PLAN §5).

## D-004 학습 데이터/가중치 라이선스: private 진행, 리스크 보류
- 현 단계는 비공개(private) 개발이므로 모델 가중치 학습 데이터 라이선스 리스크(R-L2)는 **오너 수용·보류** 처리. 모델 선택은 품질·성능 기준으로 한다.
- 단, 코드 라이선스 의존성(AGPL 등) 관리와 `model_registry` 기록은 유지한다(나중에 상용 공개 시 재검토 비용을 줄이기 위함).

## D-005 예산: 무료 우선, 곡당 2,000원 미만이면 유료 허용
- 운영 원가 상한: **곡 1개 처리(분석+편곡+렌더) 당 2,000원 미만**.
- 배포 설계는 "무료 티어 + 사용량 비례 과금(서버리스 GPU)" 조합으로 한다. 상세: ARCHITECTURE §12.
- 어떤 유료 리소스도 실제 생성 전 오너 승인 필요(기존 원칙 유지).

## D-006 Claude API(LLM) 사용 승인하지 않음
- LLM 공급자는 **사용하지 않는다**. Strategy Layer는 **규칙 기반 결정론적 전략만** 사용한다(`plan_source = "rules"`).
- 자연어 제약 입력(FR-AR-5의 자연어 부분)은 MVP에서 제거하고, **구조화 제약 UI**만 제공한다.
- `StrategyAdapter` 인터페이스는 유지하되 LLM 구현체는 만들지 않는다(향후 승인 시 추가 가능, 로컬 오픈소스 LLM도 그때 검토).
- 이에 따라 API의 `use_llm`, `natural_language_constraints`, DB의 `llm_usage`는 MVP에서 사용하지 않는다.

## D-007 (CTO 판단) 인증: 자체 JWT 인증으로 시작
- Supabase Auth 대신 **FastAPI 자체 인증**(email + password, Argon2id 해시, JWT)으로 시작한다. 이유: 무료·로컬 완결·외부 의존 없음(D-005). 토큰 검증부는 교체 가능하게 분리하여 추후 Supabase/OAuth로 전환 가능.
- 브라우저는 httpOnly·SameSite=Lax 쿠키로 토큰을 보관(XSS 시 토큰 탈취 방지), Next.js가 `/api/*`를 API로 프록시하여 same-origin 유지. 쿠키 인증 상태의 변경 요청은 `X-CSRF-Token` 헤더(더블 서브밋) 필수.

## D-008 (CTO 판단) Phase 1 업로드 경로
- Phase 1은 업로드를 **API 경유 스트리밍**으로 처리한다(로컬 파일시스템 스토리지 백엔드와 S3 호환 백엔드 모두에서 동작). 대용량 직접 업로드(presigned)는 S3 백엔드 운영 시 추가한다(API_SPEC §3.1은 목표 설계로 유지).
