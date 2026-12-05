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

## D-009 (CTO 판단, Phase 2) 분석 모델 스택 — 전부 무료·오픈소스·CPU 실행
- 음원 분리: **Demucs v4 `htdemucs`** (MIT, 4-stem). `htdemucs_ft`는 4배 느려 CPU 운영에서 제외(옵션으로 남김).
- 다성 채보: **Basic Pitch 0.4 (ONNX 백엔드)**. TensorFlow 의존성은 Python 3.12+ 휠이 없어 uv `override-dependencies`로 제거(ONNX 런타임만 사용).
- 피아노 전용: **piano_transcription_inference (Kong et al., ByteDance)** — `solo_piano` 힌트/평가에서만 사용(165 MB 가중치).
- 멜로디(단선율 f0): **torchcrepe `tiny`** (full 대비 CPU 약 15배 빠름) + 자체 f0→음표 분할(파라미터는 평가셋과 분리된 튜닝셋에서 결정). 비교용 **pYIN**(librosa).
- 템포/비트/박자/키/코드/구조: **librosa 기반 자체 구현**(코드 HMM, Krumhansl 키 프로파일, Laplacian 구조 분할). Beat This!/madmom은 미도입(라이선스·설치 부담) — 필요 시 어댑터로 교체 가능.
- **MT3 미통합**: JAX/T5X 스택이 무겁고 Python 3.12+ / CPU에서 실용적 추론이 어려움. `Transcriber` 프로토콜·모델 비교 구조는 MT3를 추가할 수 있게 설계됨(Phase 5 연구 트랙 후보).
- 유료 API·GPU 리소스는 생성하지 않음(D-005). 측정된 CPU 처리시간은 docs/EVAL_REPORT_PHASE2.md.

## D-010 (CTO 판단, Phase 2) 신뢰도(confidence)는 보정되지 않은 상대 지표
- 음표/코드/키/템포 신뢰도는 모델 확률·안정성·분리 품질을 결합한 **상대 지표**이며 정확도 확률이 아니다. 모든 출력에 `confidence_calibrated: false`를 기록하고 UI에도 명시한다.
- 보정(calibration)은 사용자 교정 데이터가 쌓이는 Phase 4 이후 수행.

## D-011 (CTO 판단, Phase 2) 분석 작업 분리 배포
- 분석은 별도 Celery 큐 `analysis`와 별도 이미지 `worker-ml`(torch CPU + 모델 가중치 내장)에서 실행. API/편곡 워커 이미지는 가볍게 유지.
- 선택 단계(분리·비교 모델·구조 분석) 실패는 작업 실패가 아니라 **degraded**로 기록하고 가능한 결과를 반환. 입력 자체 문제(무음·손상·너무 짧음)나 모든 채보 모델 실패만 작업 실패.

## D-012 (CTO 판단, Phase 3) 편곡 계획 계층은 규칙 기반 전략으로 구현 (D-006 적용)
- 지시서의 "LLM이 역할 배정·스타일·보이싱 전략·대선율 여부·화성 변경 범위를 결정"은 `StrategyProvider` 인터페이스 뒤의 **`RuleStrategy`**로 구현한다. 결과는 항상 `plan_source="rules"`(사용자가 역할을 수정하면 `"rules+user"`)로 IR·리포트·UI에 표시한다.
- 승인된 LLM(또는 로컬 모델)이 생기면 같은 `ArrangementPlan` 스키마를 출력하는 구현체를 추가하고, 기존 검증(스키마·멜로디 담당 1개·편성 호환)을 그대로 통과해야 한다.

## D-013 (CTO 판단, Phase 3) 음 배분 최적화는 CP-SAT 대신 동적계획법·빔 탐색
- AI_PIPELINE §6.2의 CP-SAT 설계 대신, 멜로디 옥타브는 프레이즈 단위 DP, 화성은 슬라이스 내 빔 + 슬라이스 간 Viterbi, 계획 수준은 K개 후보 평가로 구현했다. 의존성 없이 순수 Python으로 4분 곡 기준 수 초 내 동작하며 결정론적이다.
- 하드 제약 보장은 최적화 내부가 아니라 **검증기 + 자동 수정 + 재검증**으로 한다. 평가 648회에서 미해결 오류 0건.

## D-014 (CTO 판단, Phase 3) 분석 입력의 가독성 정렬과 우선순위 규칙
- 분석 IR은 16분음표 격자로 정렬하고, 대부분의 온셋이 8분 위치에 있으면 남은 16분 위치 온셋을 8분 격자로 정리한다(채보 지터 제거). 오라클(정답) 입력에는 적용하지 않는다.
- 제약 위반 음은 **옥타브 수정 → 다른 파트로 이동 → 격자 칸 이동(리듬 단순화) → 병합/생략** 순으로 처리하고 모든 단계를 변경 이력에 남긴다. 원곡 보존 모드에서 멜로디는 밀도(초당 음 수) 제한으로 줄이지 않고 경고로 보고한다.
