# TEST PLAN

> 상태: Phase 0 초안 v0.1 · 2026-12-04

---

## 1. 테스트 전략 개요

이 서비스의 품질은 세 층위로 나뉘며 각각 다른 테스트 방법이 필요하다.

| 층위 | 질문 | 방법 |
|---|---|---|
| 소프트웨어 정확성 | 코드가 명세대로 동작하는가? | 단위/통합/계약/E2E/속성 기반 테스트 |
| AI 분석 정확도 | 음원에서 음악 정보를 얼마나 정확히 뽑는가? | 정답 주석 평가셋 + mir_eval 지표, 회귀 추적 |
| 음악적 품질·연주성 | 결과가 연주 가능하고 음악적으로 좋은가? | Validation 규칙 테스트, 결함 주입 코퍼스, 전문 연주자 블라인드 평가, 실제 연주 테스트 |

## 2. 테스트 피라미드 & 도구

| 종류 | 대상 | 도구 | 실행 시점 |
|---|---|---|---|
| 단위 | IR 모델, 양자화, 화성 분석, 옵티마이저, 규칙 | pytest, hypothesis | 모든 PR |
| 속성 기반 | IR 불변식, 직렬화 왕복, 이조 공식, 마디 길이 | hypothesis | 모든 PR |
| 골든 파일 | MusicXML/MIDI 출력, 편곡 결과 해시 | pytest + 스냅샷(syrupy) | 모든 PR |
| 어댑터 계약 | 각 어댑터가 Protocol·출력 스키마 준수 | pytest (mock + 실제 소형 오디오) | PR(mock) / nightly(실제 모델) |
| 통합 | API ↔ DB ↔ Celery ↔ Storage | pytest + docker compose(testcontainers) | 모든 PR |
| API 계약 | OpenAPI 스키마 ↔ 구현 | schemathesis | 모든 PR |
| 프론트 단위 | 컴포넌트, 상태, IR 유틸 | Vitest + Testing Library | 모든 PR |
| E2E | 사용자 플로우 | Playwright | main 머지, nightly |
| 평가(분석) | 채보/비트/키/코드 정확도 | mir_eval, 자체 스크립트 | 스모크: PR / 전체: 주간 |
| 평가(편곡) | Validation 통과율, Fidelity, 결정론 | 자체 하네스 | PR(소형) / 주간 |
| 성능 | 처리 시간, 메모리, GPU | pytest-benchmark, k6 | 주간 / 릴리스 |
| 보안 | 권한, 업로드 공격, 의존성 | 자체 테스트 + pip-audit, npm audit, trivy, gitleaks, ZAP baseline | PR / 릴리스 |
| 라이선스 | 금지 라이선스 의존성 유입 | pip-licenses, license-checker | 모든 PR |

커버리지 목표: `orchestrator_core` 라인 85% / 분기 75%, `validate/` 95%, API 80%.

## 3. 모듈별 핵심 테스트 케이스

### 3.1 Musical IR
- 불변식(MUSICAL_IR §8) 각각에 대한 위반 케이스 → 검증기 거부
- Rational 정규화(2/4 → 1/2), 분모 상한
- canonical JSON 해시 안정성(키 순서/공백 무관)
- 스키마 마이그레이션 v1.0 → v1.1 왕복
- production 환경에서 `execution_mode=mock` IR 저장 거부

### 3.2 양자화
- 고정 템포 합성 데이터(정답 기보 → 합성 연주 시간 + 지터 ±20ms) → 양자화 → 원 기보 복원율 ≥ 98%
- 셋잇단, 점음표, 못갖춘마디, 6/8, 3/4, 박자 변경, 점진적 rit.(±10%) 케이스
- 스윙 8분음표 감지
- 레벨별 최소 음가 제한

### 3.3 분석 어댑터
- mock 어댑터: 결정론적 출력, `execution_mode=mock` 태깅 확인
- 실제 어댑터(nightly): 3~10초 테스트 클립에 대한 출력 스키마·범위 검사, 알려진 클립(단일 사인파 A4, C장조 스케일, 메트로놈 120BPM)에 대한 정답 근사
- 폴백: GPU 불가 시 CPU 실행 + `degraded=true` 기록
- 손상/무음/극단적 길이 파일 처리

### 3.4 키/코드/구조
- 합성 화성 진행(I–IV–V–I 등 다양한 키, 전위 포함)을 렌더링 → 인식 정확도
- 전조 구간 검출

### 3.5 편곡 엔진
- **Mode A 보존성**: 기호 입력 → Mode A → 원 멜로디 pitch class·온셋 100% 유지(음역 이동 허용), 화성 루트 유지
- **Mode A 금지 사항**: `origin.operation`에 `generated_*`가 존재하지 않음
- **Mode B 반응성**: fidelity 20/50/80 → melody_pitch_preservation 단조 증가
- 역할 고정 제약 준수, 쉼 제약 준수, 금지 주법 미사용
- 키 변경 시 전 음표 정확히 이조, 템포 변경 시 tempo_map만 변경
- 결정론: 같은 입력+seed+버전 → 동일 IR sha256
- LLM off / LLM 오류 / LLM 스키마 위반 출력 → 규칙 전략 폴백, `plan_source` 정확
- 옵티마이저 infeasible 케이스(예: 플루트 1대에 4성부 화음만 존재) → 우선순위 기반 음 생략 + 명확한 경고, 크래시 없음

### 3.6 Validation Engine
- 규칙별 양성(위반 검출)/음성(정상 미검출) 최소 5케이스씩
- **결함 주입 코퍼스**: 정상 편곡 100개에 결함(음역 이탈, 불가능 더블스톱, span 초과, 마디 길이 오류, 호흡 없는 20초 프레이즈 등)을 무작위 주입 → 검출률 ≥ 95%
- 자동 수정 후 재검증 ERROR 0, 수정이 멜로디를 훼손하지 않음(멜로디 pitch class 유지)
- 독립성: import-linter로 `validate` → `arrange` import 금지 CI 검사

### 3.7 Export
- MusicXML 4.0 XSD 검증
- Verovio(파이썬) 로드 오류 0, OSMD(headless Chromium) 렌더 오류 0
- MusicXML → IR → MusicXML 왕복 동일성
- MIDI: 트랙 수, 프로그램 번호, 템포 메타, 음표 수 일치
- PDF: 페이지 수 범위, 시각 회귀(픽셀 diff 임계값)
- Audio: 길이 = 곡 길이 ± 1초, 무음 아님, 클리핑 없음

### 3.8 API / 보안
- 인증 없는 요청 401, 타인 리소스 404
- presigned URL 만료 후 403
- 업로드: 확장자 위장(.mp3로 위장한 실행파일), 0바이트, 초대형 헤더, 악성 MusicXML(XXE, billion laughs), .mxl zip bomb → 거부
- JSON Patch 화이트리스트 밖 경로 → 422
- 레이트 리밋/쿼터 경계값
- RLS: DB 레벨에서 다른 `auth.uid()`로 조회 시 0행

### 3.9 프론트엔드 / E2E
- 업로드 진행률 표시, 실패/재시도
- 분석 진행률(SSE) → 완료 화면
- **MOCK 배지**: dev-mock 프로필 결과에 배지 표시 / production 프로필에선 없음
- 분석 교정(키 변경) → 새 버전 생성
- 편곡 생성 → 뷰어 렌더 → 재생 커서 이동 → 검증 이슈 클릭 시 마디 하이라이트
- 내보내기 다운로드 파일 형식 검사

## 4. 결정론 & 재현성 테스트
- 모든 난수는 `seed` 기반 `numpy.random.Generator`/`random.Random` 주입. 전역 난수 사용 금지(lint 규칙).
- GPU 비결정성: 분석 결과는 허용 오차 비교(온셋 ±10ms), 편곡은 CPU에서 완전 결정론.

## 5. AI 분석 평가셋

### 5.1 구성 원칙
- 입력 클래스별(PRD T1~T4) 최소 20곡, 총 100곡 이상 목표.
- **라이선스**: 평가셋은 내부 평가용으로만 사용하더라도 각 데이터셋 라이선스를 확인하고 `eval/datasets.yaml`에 기록. 비상업 라이선스 데이터의 상업 서비스 내부 평가 사용 가능 여부도 법무 검토 대상.
- **가장 확실한 경로: 자체 제작 평가셋** — 퍼블릭 도메인 악보(IMSLP 등에서 저작권 만료 곡, 단 개별 판본 권리 확인)를 연주자에게 녹음 의뢰(비용 발생 → 승인 필요) 또는 고품질 샘플 렌더링으로 정답 주석 보유 데이터 제작.

### 5.2 후보 공개 데이터셋 (라이선스 원문 확인 필요)

| 데이터셋 | 용도 | 알려진 라이선스(검증 필요) |
|---|---|---|
| MAESTRO v3 | 피아노 채보 | CC BY-NC-SA 4.0 |
| MusicNet | 클래식 소편성 채보 | CC BY 4.0(라벨) — 확인 필요 |
| Slakh2100 | 합성 다중악기 채보 | CC BY 4.0 — 확인 필요 |
| URMP | 소편성 실연, 악기별 | 연구용 — 확인 필요 |
| GuitarSet | 기타 | CC BY 4.0 — 확인 필요 |
| MedleyDB (+Pitch) | 멜로디·스템 | CC BY-NC-SA — 확인 필요 |
| Bach10 | 4성부 실내악 | 연구용 — 확인 필요 |
| MUSDB18-HQ | 분리 품질 | 연구 전용(비상업) |
| GTZAN/Ballroom/Hainsworth 등 비트 주석 | 비트 | 각기 상이 |
| McGill Billboard / Isophonics 코드 주석 | 코드 | 주석은 공개, 오디오는 별도 확보 필요 |

### 5.3 지표

| 항목 | 지표 | 도구 |
|---|---|---|
| 음표 채보 | Note onset P/R/F1 (50ms), onset+offset F1, onset+pitch F1 | `mir_eval.transcription` |
| 멜로디 | Raw Pitch Accuracy, Overall Accuracy, + 음표 단위 F1 | `mir_eval.melody` |
| 비트 | F-measure(70ms), CMLt, AMLt | `mir_eval.beat` |
| 다운비트 | F-measure | `mir_eval.beat` |
| 키 | MIREX weighted score | `mir_eval.key` |
| 코드 | WCSR (root, majmin, sevenths), 분할 품질 | `mir_eval.chord` |
| 구조 | 경계 F(0.5s/3s), pairwise F | `mir_eval.segment` |
| 분리 | SDR / SI-SDR | museval 등 |
| 신뢰도 보정 | ECE(Expected Calibration Error), 신뢰도 구간별 정확도 | 자체 |
| 기보 품질 | 양자화 후 마디·음가 정확도(기호 정답 대비), MV2H 계열 지표 검토 | 자체 |

### 5.4 회귀 정책
- 주간 전체 평가 결과를 `eval/reports/`에 저장, 이전 대비 지표가 0.02 이상 하락하면 PR 머지 차단(해당 어댑터 변경 시).
- 모델 교체 시: 동일 평가셋에서 우위 + 라이선스 승인 + 처리시간 예산 내.

## 6. 음악적 품질 평가 (사람)

### 6.1 블라인드 전문가 평가
- 평가자: 현역 연주자/편곡자 최소 3인(비용 발생 → 승인 필요; 초기엔 자원봉사/지인 네트워크)
- 자료: 동일 곡의 (a) 우리 Mode A, (b) 우리 Mode B, (c) 인간 편곡(가능 시), (d) 단순 베이스라인(채보 MIDI를 음역 클리핑만 한 결과) — 순서 무작위
- 척도(1~5): 연주 가능성, 파트 독립성/흥미, 화성적 정확성, 원곡 인지도, 악보 가독성, 전체 음악성
- 통계: 평균 + 95% CI, 평가자 간 일치도(Krippendorff α)

### 6.2 실제 연주 테스트(베타 전 필수)
- 아마추어 앙상블 2팀 이상이 실제로 초견/연습 후 연주 → 연주 불가 지점, 기보 오류 수집 → Validation 규칙 보강.

## 7. 성능 테스트
- 분석: 1/4/8분 곡, CPU/GPU 별 p50/p95, 피크 메모리, VRAM
- 편곡: 편성 크기(2~10 파트) × 곡 길이 → 시간
- API: k6 100 RPS 읽기, 동시 업로드 20, SSE 연결 500
- 목표: PRD NFR-1, NFR-2

## 8. 테스트 데이터 관리
- 작은 테스트 오디오(합성/퍼블릭 도메인 렌더)는 git LFS 또는 `tests/fixtures`(≤ 수 MB).
- 대형 평가셋은 저장소 외부(접근 제어 스토리지), 매니페스트(해시)만 git.
- 사용자 업로드 데이터는 동의 없이 테스트/학습에 사용하지 않는다.

## 9. 품질 게이트 요약

| 게이트 | 조건 |
|---|---|
| PR 머지 | lint/type/test/coverage/license/secret 스캔 통과, 스모크 평가 회귀 없음 |
| Phase 종료 | ROADMAP Exit Criteria |
| 릴리스 | E2E 전체 통과, 보안 스캔 critical 0, 성능 SLO, 평가 리포트 첨부 |
