# DEVELOPMENT ROADMAP

> 상태: Phase 0 초안 v0.1 · 2026-12-04
> 각 Phase는 **Exit Criteria(종료 기준)를 모두 통과**해야 다음 Phase로 진행한다. 기간은 시니어 2~3인 기준 추정치이며, 오너 검토 후 확정한다.

---

## 0. 순서 조정 제안 (원 지시 대비)

원 지시의 Phase 순서(2: 분석 → 3: IR/악기 DB → 4: Mode A …)를 다음과 같이 **일부 조정**할 것을 제안한다.

1. **IR과 악기 DB를 분석 파이프라인보다 먼저(또는 동시에)** 만든다. 분석 파이프라인의 출력 형식이 IR이기 때문이다. → Phase 2와 3의 순서를 바꾸거나 병행.
2. **기호 입력(MIDI/MusicXML) 경로를 Phase 3에 포함**한다. 편곡 엔진(Phase 4~6)을 채보 오류와 무관하게 개발·평가할 수 있다. 오디오 분석 품질 개선(연구 성격, 불확실성 큼)과 편곡 엔진 개발(공학 성격)을 병렬화하는 핵심 장치다.
3. **Validation Engine의 핵심 규칙(음역/동시음/마디 구조)은 Phase 4와 함께** 만든다. Mode A 개발 중에도 결과 검증이 필요하다. Phase 6는 고급 규칙(주법, 성부진행, 자동 수정 루프) 완성 단계로 정의.

아래 로드맵은 이 조정을 반영한다(번호는 원 지시와 동일하게 유지, 내용만 조정).

## 1. 타임라인 개요 (추정)

```
주차:      1   2   3   4   5   6   7   8   9  10  11  12  13  14  15  16  17  18  19  20  21  22  23  24
Phase 0  ███
Phase 1      ████
Phase 3          ████████                                   (IR + 악기DB + 기호입력)
Phase 2          ████████████████                           (오디오 분석, 병렬)
Phase 4                  ████████
Phase 6a                 ████████                           (핵심 검증 규칙)
Phase 7                          ██████                     (출력: MusicXML/MIDI/PDF/Audio)
Phase 5                              ██████████
Phase 6b                                       ████
Phase 8                                    ████████
Phase 9                                            ██████
Phase 10                                                 ██████████████
Research ·····························································  (MT3/RoFormer/코드 모델, 상시)
```
MVP(내부 알파): ~16주, 공개 베타: ~24주. 오디오 분석 품질 목표 미달 시 일정이 아니라 **제품 범위(지원 입력 클래스)**를 조정한다.

## 2. Phase 상세

### Phase 0 — 요구사항 및 아키텍처 설계 (현재)
- 산출물: docs/ 10종 문서
- 추가 작업(오너 승인 후):
  - 모델 라이선스·학습데이터 매트릭스 원문 확인(`models/manifest.yaml`) 및 법무 검토 요청
  - 평가셋 구성 계획 확정(TEST_PLAN §5) — 라이선스 가능한 평가 데이터 목록
  - 기술 스파이크(1주 내): Demucs+Basic Pitch+torchcrepe를 샘플 5곡에 실행해 처리시간·품질 감 잡기 (로컬 CPU)
- **Exit**: 오너 문서 승인, PRD §11 미해결 질문 답변, 라이선스 리스크 수용 결정

### Phase 1 — 프로젝트 기반 구조와 웹서비스
- 모노레포 스캐폴딩, docker compose(postgres, redis, minio, api, web, worker-cpu)
- FastAPI 골격: health, auth(JWT 검증), projects CRUD, OpenAPI 생성 → TS 클라이언트
- Next.js 골격: 로그인, 프로젝트 목록/생성, 레이아웃, i18n(ko/en)
- Celery 기본 태스크 + jobs/job_steps + SSE
- CI: lint(ruff, mypy --strict, eslint, tsc), 테스트, Alembic 왕복, gitleaks, 의존성 라이선스 검사(pip-licenses / license-checker → AGPL/GPL 차단 리스트)
- **Exit**: `docker compose up`으로 로그인→프로젝트 생성→더미 job 진행률 표시 E2E 통과, CI green, 커버리지 기준 설정

### Phase 3 — Musical IR, 악기 데이터베이스, 기호 입력 (앞당김)
- IR Pydantic 모델, JSON Schema 생성, 불변식 검증기, 직렬화(zstd, canonical hash), 마이그레이션 프레임워크
- 악기 프로파일 YAML 5종 + 스키마 검증 + 오버라이드 해석 + DB 시드
- MIDI 가져오기(pretty_midi) → 양자화 → 철자 추정, MusicXML 가져오기(music21) → IR
- 트랙 역할 추정(멜로디/베이스/화성) for 기호 입력
- 기호 기반 키/코드 분석
- **Exit**: IR 라운드트립(MusicXML→IR→MusicXML) 골든 테스트 통과(음표·박·마디 동일), 악기 프로파일 불변식 테스트, 이조 공식 테스트, 속성 기반 테스트(hypothesis)로 불변식 검증

### Phase 2 — 음원 업로드 및 음악 분석 파이프라인 (병렬)
- 업로드(presigned, 진행률, 재개), 서버 검증(ffprobe 샌드박스), 보존기간
- Adapter 프레임워크 + registry + mock/production 구분 + 프로덕션 mock 차단
- 우선순위(D-003): 팝/보컬곡 경로 → 합주곡 경로
- 어댑터: Demucs, Basic Pitch, piano_transcription, torchcrepe, Beat This!/librosa, 자체 key/chord/structure
- 입력 분류기 v1, 라우팅, 융합/신뢰도 v1, 양자화 v1
- 분석 검토 UI(요약, 템포/키/코드/섹션 편집, 멜로디 피아노롤, 저신뢰 히트맵, 스템 재생)
- 평가 하네스(`eval/`): mir_eval 기반 리포트 자동 생성
- **Exit**: (1) 평가셋 지표가 PRD §9 목표 달성 **또는** 미달 항목에 대해 범위 조정 결정 문서화, (2) 4분 곡 처리시간 측정치 기록(CPU, 가능하면 GPU), (3) mock 결과가 UI에서 명확히 구분됨을 E2E로 검증, (4) 실패 주입 테스트(손상 파일, GPU OOM → CPU 폴백) 통과

### Phase 4 — Original Preservation Engine (+ Phase 6a 핵심 검증)
- ArrangementContext, Policy 인터페이스, 공통 Optimizer(CP-SAT + Viterbi)
- Mode A: 레이어→파트 매핑, 옥타브 재배치, 보이싱 조정, 동시음 축소 우선순위(멜로디 > 베이스 > 코드 3·7음 > 5음 > 중복음), 저신뢰 음표 처리 정책
- Skeleton Preservation 하위 모드(골격만 보존)
- 6a: Validation 핵심 규칙(RANGE_*, POLYPHONY_MAX, MEASURE_DURATION, DOUBLE_STOP_INVALID, PIANO_SPAN) + 리포트
- **Exit**: 기호 입력 평가곡 20곡 × 편성 4종에서 ERROR 0건, note_retention ≥ 목표(곡별 기록), 결정론성 테스트(동일 seed 동일 해시), 성능(4분 곡 ≤ 10초)

### Phase 7 — 악보 및 MIDI 생성 (앞당김: Phase 4 직후)
- IR → MusicXML 4.0 라이터(총보/파트, 음자리표 전환, 이조 구조, 리허설 마크, 다이내믹, 아티큘레이션)
- IR → MIDI(Type 1), Verovio PDF 렌더 워커, FluidSynth 오디오 렌더 워커
- **Exit**: MusicXML이 XSD 검증 통과 + MuseScore/OSMD/Verovio에서 로드 오류 0 (CI에서 Verovio·OSMD headless 로드 테스트), MIDI 라운드트립, PDF 시각 회귀(스냅샷 diff) 통과

### Phase 5 — AI Re-arrangement Engine
- Strategy Layer: 규칙 전략 v1(섹션 기능 기반 텍스처 계획), ArrangementPlan 스키마
- ~~LLM Adapter~~ — D-006으로 제외. 규칙 전략 고도화(섹션 기능·에너지 곡선 기반)
- 보이싱 생성기, 텍스처 패턴 라이브러리(스타일 4종 × 역할), 대선율 생성기, fidelity 매핑, 키/템포 변경
- 구조화 제약 UI(역할 고정, 쉼, 주법 금지, 음역 제한)
- **Exit**: Fidelity Metrics가 설정값에 단조(monotonic) 반응(fidelity↑ → 보존 지표↑) 테스트, 전문가 파일럿 평가(곡 10 × 평가자 3) 평균 ≥ 3.0(베타 목표 3.5)

### Phase 6b — Validation Engine 완성
- 고급 규칙(LEAP, FAST_PASSAGE, BREATH, TECHNIQUE, PARALLEL_PERFECT, VOICE_CROSSING, DYNAMIC_REGISTER), 자동 수정 루프(≤3회), 규칙별 i18n 메시지, UI 하이라이트 연동
- **Exit**: 규칙별 양성/음성 테스트 케이스 100%, 의도적 결함 주입 코퍼스에서 검출률 ≥ 95%, 오탐률 ≤ 5%(연주자 리뷰 기준)

### Phase 8 — 웹 악보 편집 및 재생
- OSMD 뷰어(총보/파트 전환, 페이지네이션), Tone.js 재생 + 커서 동기화, 파트 솔로/뮤트, 템포 조절
- 경량 편집: 음 선택/음높이 변경/삭제/옥타브 이동, 마디 범위 재생성, 실시간 재검증 표시
- **Exit**: Playwright E2E(업로드→분석→편곡→편집→내보내기), 200마디 총보 렌더 ≤ 3초(데스크톱 기준), 접근성 점검

### Phase 9 — 사용자 관리 및 프로젝트 저장
- Supabase Auth(이메일+OAuth), 프로필, 프로젝트 버전 이력, 쿼터/사용량, 완전 삭제 플로우, 약관/개인정보 동의, 저작권 신고(DMCA 유사) 접수 절차
- **Exit**: RLS 침투 테스트(타 사용자 리소스 접근 0), 삭제 SLA 테스트, 쿼터 경계 테스트

### Phase 10 — 테스트, 최적화, 실제 배포
- 부하 테스트(k6), GPU 오토스케일 설계, 모델 ONNX/half precision 최적화, 비용 대시보드
- 보안 점검(OWASP ASVS L2 체크리스트, 의존성 스캔, 컨테이너 스캔), 백업/복구 리허설
- 스테이징 → 클로즈드 베타 → 공개 베타
- **배포 리소스 생성·비용 발생은 오너 승인 후에만**
- **Exit**: SLO 충족(NFR), 베타 사용자 평가, 장애 대응 런북

## 3. 상시 트랙

| 트랙 | 내용 |
|---|---|
| Research | MT3/YourMT3, RoFormer, 학습형 코드 인식, 합성 데이터 — AI_PIPELINE §10 기준 충족 시 어댑터 교체 |
| Eval | 매 PR에서 소형 평가셋(스모크), 주 1회 전체 평가셋 → 대시보드, 회귀 시 머지 차단 |
| Legal | 모델 라이선스 매트릭스 유지, 약관 개정 |
| Musician Review | 격주 연주자 리뷰 세션(편곡 품질·연주성 피드백) |

## 4. 완료 정의 (Definition of Done) — 모든 작업 공통

1. 코드 + 타입(mypy strict / tsc strict) + 테스트 통과
2. 문서(API 변경 시 OpenAPI·이 docs 갱신)
3. mock/임시 구현은 코드·UI·문서에 `MOCK`/`TEMPORARY` 명시, 이슈 트래커에 실구현 티켓 존재
4. 보안 체크(입력 검증, 권한 검사), 비밀 미포함
5. 리뷰 승인
6. **테스트를 통과하지 못한 기능은 완료로 보고하지 않는다**
