# AI PIPELINE — 음악 분석 및 편곡 AI 파이프라인

> 상태: Phase 0 초안 v0.1 · 2026-12-04
> 이 문서의 정확도 수치는 공개 논문·벤치마크에서 보고된 **대략적 범위**다. 실제 수치는 Phase 2에서 우리 평가셋(TEST_PLAN §5)으로 직접 측정해 갱신한다. "검증 필요"로 표시된 라이선스 항목은 Phase 0 종료 전 원문 확인 + 법무 검토 대상이다.

---

## 1. 핵심 질문에 대한 결론 (Executive Answers)

| 질문 | 결론 |
|---|---|
| 다중 악기 음원에서 정확한 음표를 추출할 수 있는가? | **아니오(전체 음표 수준에서는).** 혼합 음원 다성 채보는 미해결 연구 문제다. 단, (1) 피아노 독주, (2) 단선율, (3) 보컬 멜로디 + 베이스 + 코드 골격은 실용 수준으로 추출 가능하다. 제품은 "골격 추출 + 신뢰도 표시 + 사용자 교정 + 기호 입력 경로"로 설계한다. |
| Source separation의 한계는? | 4-stem(보컬/드럼/베이스/기타)만 신뢰 가능. 현악기·목관 간 분리 불가. 분리 아티팩트(블리딩, 위상 잡음)가 채보 오검출을 만든다. "other" 스템은 여러 악기가 섞인 채로 남는다. |
| 오픈소스 모델 조합 순서는? | 입력 분류 → (필요시) Demucs 분리 → 비트/템포 → 키/코드(크로마) → 스템별 채보(보컬=CREPE, 베이스=단선율 피치, 피아노=피아노 전용, 기타=Basic Pitch) → 융합/신뢰도 → 양자화. §5 |
| 실제 연주 가능한 악보는 어떻게? | 악기 DB 제약을 **생성 단계의 하드 제약**(CP-SAT/DP 최적화)으로 넣고, 독립 Validation Engine으로 재검증 + 자동 수정 루프. LLM은 음표를 만들지 않음. §6 |
| Mode A/B 분리는? | 같은 AnalysisIR, 다른 Policy 객체. A는 "새 음 생성 금지·원음 보존 손실 최대 가중", B는 "골격만 사용·텍스처 생성 허용". ARCHITECTURE §5.3 |
| 음표 신뢰도 평가는? | 모델 확률 + 스템 품질 + 모델 간 일치 + 화성 적합도 + 길이 안정성 결합 후 평가셋으로 보정. MUSICAL_IR §7 |
| 처리 비용/GPU? | 4분 곡 기준 GPU(T4/L4급) 약 30~90초, VRAM 4~8 GB. 서버리스 GPU 곡당 약 30~170원, CPU-only 무료 구성 가능(5~12분). LLM 미사용(D-006). 예산 상한 곡당 2,000원(D-005) 충족. §8, ARCHITECTURE §12 |
| 라이선스 상용 적합성? (D-004: private 진행으로 가중치 리스크 보류) | 코드 대부분 MIT/Apache/BSD로 적합. **위험은 가중치의 학습 데이터**(MUSDB18, MAESTRO 등 비상업 데이터셋). madmom 모델·Essentia는 비상업/AGPL로 제외. §9 |

## 2. 기술적 현실 평가

### 2.1 채보 정확도 지형도 (문헌 기반 대략치, note onset F1)

| 입력 유형 | 대표 기술 | 대략 F1 | 제품 판단 |
|---|---|---|---|
| 피아노 독주(클린) | Kong et al. high-res, Onsets&Frames 계열 | 0.90~0.97 (MAESTRO) / 실환경 녹음 0.8~0.9 | ✅ Mode A 가능 |
| 단선율 악기/보컬 피치 | CREPE/PESTO/RMVPE + 음표 분할 | 피치 정확도 높음(RPA 0.9+), **음표 분할**이 오류 원인 | ✅ |
| 팝 믹스의 보컬 멜로디 | Demucs vocals → CREPE | 분리 품질에 의존, 0.6~0.8 | ✅ (교정 UI 필수) |
| 팝 믹스의 베이스 | Demucs bass → 단선율 피치 | 0.6~0.8 (옥타브 오류 빈번) | ✅ (옥타브 보정 로직) |
| 소편성 실내악(현악 4중주) | MT3 계열, Basic Pitch | 0.4~0.65, 악기 구분 정확도 낮음 | ⚠ 골격만 사용 권장 |
| 대편성 오케스트라 | MT3 계열 | 0.3~0.55 | ❌ Mode A 품질 보장 불가 |
| 기타/피아노가 섞인 팝 반주 | Demucs other → Basic Pitch | 0.4~0.6 | ⚠ 코드 추정으로 대체 |

**함의**: Mode A(원곡 보존)의 품질은 채보 품질을 넘을 수 없다. 따라서 Mode A는 입력 클래스가 `solo_piano`, `monophonic`, 기호 입력일 때 "권장", 그 외에는 "골격 기반 보존(Skeleton Preservation)" 하위 모드로 자동 전환을 제안한다(사용자에게 명시).

### 2.2 Source Separation 한계 상세

| 한계 | 영향 | 완화책 |
|---|---|---|
| 분리 가능한 스템 고정(4, 실험적 6) | 현악/관악 개별 추출 불가 | 악기별 채보 포기 → 기능적 레이어(멜로디/베이스/화성)로 접근 |
| htdemucs_6s의 piano/guitar 스템 품질 낮음 | 피아노 반주 채보 오류 | 6s는 실험 옵션, 기본은 4-stem + other 스템 다성 채보 |
| 블리딩(다른 악기 소리 잔류) | 유령 음표(ghost notes) | 스템 간 교차 검증(같은 음이 두 스템에서 검출되면 에너지 비교), 낮은 velocity 필터 |
| 학습 분포 편향(팝/록) | 클래식·국악 등에서 성능 급락 | 입력 분류기로 "분리 생략" 경로 (클래식 독주·실내악은 mix를 바로 채보) |
| 리버브·라이브 녹음 | 음 끝(offset) 부정확 | offset은 신뢰도 낮게, 기보 길이는 비트 그리드 기반 정규화 |
| 연산량 | htdemucs_ft는 htdemucs 대비 ~4배 느림 | 기본 htdemucs, 고품질 옵션으로 ft |

### 2.3 연주 시간 → 기보 변환(양자화)의 어려움

음표 검출이 완벽해도 **박자/마디/음가 추정**은 별개의 어려운 문제다(rubato, 스윙, 셋잇단, 못갖춘마디, 박자 변경). 이 단계 오류는 악보 가독성을 크게 해친다.
- 접근: 다운비트 추정 → 마디 그리드 → 비트 내 위치를 후보 그리드(2·3·4·6분할) 중 HMM/동적계획으로 선택(복잡도 페널티 포함) → 최소 음가 레벨별 제한(초급 파트는 16분음표까지).
- 스윙 감지 시 "스윙 8분음표" 기보 옵션.
- 사용자 교정: 다운비트 위치·박자표·BPM은 분석 검토 화면에서 수정 가능하고, 수정 시 양자화만 재실행(분리/채보 캐시 재사용).

## 3. 모델 후보 검토

| 기능 | 후보 | 라이선스(코드) | 가중치/학습데이터 이슈 | 하드웨어 | 결정 |
|---|---|---|---|---|---|
| Separation | **Demucs v4 htdemucs / htdemucs_ft** (Meta) | MIT | 가중치 MIT로 배포. 학습 데이터 MUSDB18-HQ(비상업 연구용) + 내부 데이터 → **법무 검토** | GPU 권장(~3–7 GB VRAM), CPU 가능 | **MVP 채택**. 원 저장소 유지보수 축소 → 포크 고정(pin) + 자체 패키징 |
| Separation | BS-RoFormer / MelBand-RoFormer | 구현체별(MIT 다수) | 커뮤니티 가중치 출처·라이선스 제각각, 일부 대회 데이터 | GPU | 연구 트랙: 품질 우위 시 라이선스 확인 후 교체(어댑터 1개) |
| 다성 채보 | **Basic Pitch** (Spotify) | Apache-2.0 | 학습 데이터에 MAESTRO 등 포함 — 가중치 Apache-2.0 배포 | CPU로 충분(실시간보다 빠름) | **MVP 채택** (범용, 피치벤드 지원, 악기 구분 없음) |
| 다성+악기 채보 | **MT3** (Google Magenta) | Apache-2.0 | 체크포인트 라이선스 **검증 필요**, JAX/T5X 기반 배포 난이도 높음 | GPU 필요 | MVP 제외(ADR-006). 연구 트랙 |
| 다성+악기 채보 | YourMT3+ (PyTorch) | **검증 필요** | 학습 데이터 혼재 | GPU | 연구 트랙에서 MT3 대체 후보로 평가 |
| 피아노 채보 | **Kong et al. (ByteDance) piano_transcription** | Apache-2.0 | MAESTRO(CC BY-NC-SA 4.0) 학습 → **법무 검토** | GPU 권장, CPU 가능 | **MVP 채택(조건부)** |
| 단선율 피치 | **torchcrepe** (CREPE) | MIT | — | CPU/GPU | **채택** |
| 단선율 피치 | PESTO / RMVPE | 검증 필요 | — | 경량 | 대안 |
| 비트/다운비트 | **Beat This!** (CPJKU, 2024) | MIT(코드) | 가중치 라이선스 **검증 필요** | CPU/GPU | **채택 후보** + librosa 폴백 |
| 비트 | madmom | BSD 코드, **모델 CC BY-NC-SA** | 비상업 | — | **프로덕션 제외** |
| 키/코드 | Essentia | **AGPL-3** | — | — | **제외** |
| 키/코드 | Chordino (NNLS) | GPL Vamp | — | — | 제외(비교 벤치마크용만) |
| 키/코드 | **자체 구현** (librosa CQT 크로마 + 템플릿 + HMM) | 자체 | 없음 | CPU | **MVP 채택** → 이후 자체 학습 모델(라이선스 클린 데이터) |
| 구조 분석 | **자체 구현** (SSM + novelty, librosa) | 자체 | 없음 | CPU | **채택** |
| 입력 분류 | **자체 경량 분류기** (휴리스틱: 스템 에너지 비율, 다성도, 스펙트럼 특징) → 이후 학습 | 자체 | — | CPU | 채택 |

## 4. 입력 유형별 라우팅

> **Phase 2 구현 라우팅 (평가 결과 반영, D-009)**: 보컬곡 → 멜로디 = CREPE tiny @보컬 스템, 화성 = Basic Pitch @other 스템, 베이스 = Basic Pitch @믹스의 C4 미만 최저음 라인. 합주/기악·분리 실패 → Basic Pitch @믹스(+파생 멜로디 skyline·베이스 최저음 층). 사용자가 "피아노 독주"를 선택하면 피아노 전용 모델이 주 모델. 아래 표는 원래 목표 설계.

```
input_class = classify(mix, quick_stems?)

solo_piano        → [분리 생략] → piano_transcription(mix) → beats → key/chord(채보 결과 + 크로마) → quantize
monophonic        → [분리 생략] → torchcrepe(mix) → note segmentation → beats → key → (chord from melody, 낮은 신뢰)
vocal_with_accomp → demucs(4 stems) → beats(mix) → key/chord(mix − vocals − drums)
                    → melody = crepe(vocals) ; bass = mono_pitch(bass) ; harmony = basic_pitch(other) [저신뢰]
small_ensemble    → [분리 생략 또는 demucs other] → basic_pitch(mix) → melody_select(최상성부 + salience)
                    → bass = 최저성부 추출 → chord(크로마+음표) → 모든 음표 confidence 하향 보정
large_ensemble    → basic_pitch(mix) (참고용) → 골격 추출만(멜로디/베이스/코드) → Mode A는 Skeleton Preservation 권장
symbolic(MIDI/XML)→ parse → (MIDI면) 양자화/철자 추정 → 트랙 역할 추정 → key/chord 분석(기호 기반, 고정확)
```

## 5. 분석 파이프라인 단계 상세

| # | 단계 | 입력 → 출력 | 구현 | 비고 |
|---|---|---|---|---|
| 0 | Preprocess | 원본 → 44.1kHz stereo FLAC, -23 LUFS 정규화(분석용 사본) | ffmpeg (샌드박스) | 길이/무음/클리핑 검사 |
| 1 | Classify | mix → input_class + 확률 | 휴리스틱 v1 | 사용자 수동 지정 가능 |
| 2 | Separate | mix → stems | Demucs | 입력 클래스별 생략 |
| 3 | Beat/Tempo | mix(+drums) → beats, downbeats, tempo_map | Beat This! / librosa | 가변 템포 지원 |
| 4 | Meter | downbeats → 박자표(구간별) | 다운비트 간격 통계 + 3/4·6/8 판별 | |
| 5 | Key | 크로마 → key_map | Krumhansl–Schmuckler/Temperley 프로파일 + HMM(전조) | |
| 6 | Chord | 비트 동기 크로마(+베이스 크로마) → chords | 템플릿 매칭(24~ 코드 사전) + HMM, 음표 기반 재평가 | MIREX majmin 0.7+ 목표 |
| 7 | Notes | stems → note events | 라우팅 표(§4) | raw 출력 보관 |
| 8 | Melody select | 후보 음표들 → melody layer | 보컬 스템 우선, 없으면 최상성부+salience+연속성 Viterbi | |
| 9 | Bass select | → bass layer | 베이스 스템 또는 최저성부, 옥타브 보정(코드 루트와의 관계) | |
| 10 | Structure | SSM → sections | 반복 탐지, 경계는 다운비트에 스냅 | |
| 11 | Fusion & confidence | 모든 결과 → 통합 IR, confidence 결합 | MUSICAL_IR §7 | |
| 12 | Quantize & spell | time_s → pos/duration, 이명동음 철자 | HMM 양자화 + 키 기반 철자 | |
| 13 | Persist | AnalysisIR v1 | | 이후 사용자 교정 → v2… |

## 6. 편곡 엔진 AI/알고리즘 설계

> **Phase 3 구현 현황 (2026-12):** 코드 `packages/orchestrator_core/src/orchestrator_core/arrange/`, 평가 [EVAL_REPORT_PHASE3.md](EVAL_REPORT_PHASE3.md).
> - Strategy Layer = **규칙 기반 `RuleStrategy`** (D-006, D-012). 후보 계획 K개 → 실현 → 검증·자동 수정 → 목적함수로 선택.
> - §6.2의 CP-SAT 대신 DP·빔·Viterbi (D-013). 하드 제약은 검증기 자동 수정으로 보장.
> - §6.3의 유사도 구간(≥80 / 50–80 / <50), 텍스처 패턴(지속·반복·싱코페이션·아르페지오 3종·스트럼·베이스 5종), 대선율(가이드톤·카운터라인), 리하모니(반복 구간, 유사도 <50)를 구현. 멜로디 장식·구조 재배치(인트로 생성)는 미구현.
> - 파이프라인 단계: `load_analysis → plan → arrange → validate → export`. 산출물: MusicXML, MIDI, `arrangement.ir.json`(stage=arranged), `arrangement-report.json`.

### 6.1 책임 분리

| 결정 | 담당 | 이유 |
|---|---|---|
| 섹션별 텍스처/역할 배정, 스타일 해석, 다이내믹 아크, 자연어 제약 해석 | **Strategy Layer** (LLM 선택적 + 규칙 기본) | 전체적 음악 판단, 설명 가능해야 함 |
| 화성 보이싱 선택 | **알고리즘**(보이싱 후보 생성 + 비용 최소화) | 정확성·결정론 |
| 음 → 악기 배분 | **최적화(CP-SAT/DP)** | 하드 제약 보장 |
| 반주 패턴·대선율 | **생성기(규칙 + 템플릿 + 탐색)** | 통제 가능, 화성 정합 보장 |
| 연주 가능성 | **Validation Engine** | 독립 검증 |

### 6.2 음 배분 최적화(공통 Optimizer)

시간 슬라이스(박 또는 화성 리듬 단위) t마다, 목표 음 집합 N_t를 파트 P에 배정:

- 변수: x[n,p,o] ∈ {0,1} — 음 n을 파트 p에 옥타브 이동 o ∈ {−2..+2}로 배정.
- **하드 제약**: 절대 음역, 동시음 수, 더블스톱 가능성(사전 계산 테이블), 피아노 손 span, 역할 고정 제약(멜로디 = 지정 파트), 멜로디 음은 반드시 1개 이상 파트에 배정.
- **비용(소프트)**:
  - 보존 손실(Mode A↑): 음 누락, 옥타브 이동량
  - 편안 음역 이탈(지속시간 가중), sweet spot 보너스
  - 성부진행: 파트별 직전 음과의 도약 크기, 교차, 병행 완전음정(스타일 의존)
  - 역할 일관성: 파트의 역할 변경 빈도(프레이즈 내 전환 페널티)
  - 화성 완전성: 3음·7음 누락 페널티, 근음 베이스 선호
  - 밸런스: 멜로디 대비 반주 음량/밀도
- 해법: 슬라이스 내부는 CP-SAT(작은 문제, ms 단위), 슬라이스 간 연결은 상위 K개 후보에 대한 Viterbi(빔 서치). 4분 곡 기준 수 초 내 목표.

### 6.3 Mode B 생성기

- **보이싱 생성기**: 코드 → 악기 음역 내 후보 보이싱(close/open/drop2, 이중음 규칙) → 6.2 비용으로 선택.
- **텍스처 패턴 라이브러리**: 스타일×역할×박자별 패턴(예: `harmony_rhythmic.repeated_eighths`, `arpeggio.alberti`, `bass.root_fifth`, `pad.sustained`). 패턴은 코드톤 슬롯(1,3,5,7, 경과음)으로 정의되어 화성에 자동 실현.
- **대선율 생성기**: 멜로디 대비 반진행·리듬 보완(멜로디가 길 때 움직이고, 움직일 때 쉼), 코드톤 강박/경과음 약박 규칙 기반 빔 서치(1~2종 대위법 규칙 완화판). 품질 메트릭: 멜로디와의 리듬 독립성, 협화도, 윤곽 다양성.
- **유사도 매핑** `fidelity ∈ [0,100]`:
  - ≥ 80: 원 멜로디 그대로, 원 화성, 텍스처만 재구성
  - 50~80: 멜로디 장식/리듬 변형 허용(±), 화성 대리코드 허용(같은 기능)
  - < 50: 리하모니제이션, 멜로디 부분 변주, 구조 재배치(인트로/아웃트로 생성)
  - 결과의 Fidelity Metrics를 측정해 목표 대비 편차를 리포트(설정이 실제 반영됐는지 검증).

### 6.4 LLM Strategy Adapter — ⛔ 사용 안 함 (D-006)

> 오너 결정으로 LLM은 사용하지 않는다. 아래는 향후 재검토를 위한 기록이며 구현하지 않는다. Strategy Layer는 **규칙 기반 전략**만 구현: 섹션 기능(intro/verse/chorus…)·반복 그룹·에너지 곡선(RMS, 음표 밀도)·편성·스타일 → 역할 배정 표·텍스처 패턴·다이내믹을 결정하는 결정론적 규칙 + 점수화 탐색.

(기록용, 미구현)

- 모델: 외부 LLM API(오너 미승인), 구조화 출력(`output_config.format`)으로 `ArrangementPlan` JSON Schema 강제, `thinking: {type: "adaptive"}`. 거절(refusal) 대비 서버측 fallback 설정 및 실패 시 규칙 전략으로 폴백.
- 입력(요약만, 음표 원본 미전송): 섹션 목록·길이, 코드 진행 요약, 멜로디 음역/밀도 통계, 편성·난이도, 스타일, 사용자 제약(자연어).
- 출력은 스키마 검증 → 규칙 전략과 비교 검증(예: 음역상 불가능한 역할 배정 거부) → 병합.
- 비용 추정: 입력 ~10–20K 토큰, 출력 ~3–6K(사고 토큰 포함 시 증가) → 정가 기준($4/$20 per MTok) 편곡 1회 약 **$0.10~0.30**. 시스템 프롬프트·스키마는 prompt caching으로 절감.
- **LLM 없이도 완전 동작**: 규칙 전략이 기본이며, LLM 사용 여부는 결과 메타데이터(`plan_source`)에 기록.
- 오너 승인 전에는 `LLM_PROVIDER=none`.

## 7. 사용자 교정 루프 (Human-in-the-loop)

정확도 한계를 제품으로 흡수하는 핵심 장치.
1. 분석 검토 화면: 저신뢰 구간 히트맵, 비트 그리드 탭 템포 보정, 키/코드 드롭다운(대안 후보 제시), 멜로디 피아노롤 편집.
2. 교정은 IR 새 버전 + JSON Patch 이력. 다운스트림(양자화/편곡)만 재계산.
3. 교정 데이터(동의 시)는 confidence 보정과 모델 개선에 활용.

## 8. 처리 비용 & GPU 요구사항 (추정, Phase 2에서 실측 갱신)

> **Phase 2 실측 (2026-12-05, 4 vCPU Xeon 2.3 GHz, CPU 전용, 4분 곡, 운영 설정)**: 전체 **106초**(RTF 0.44) — 분리 73초, 채보 25초(CREPE tiny + Basic Pitch), 리듬·화성·구조·IR 6초. 최대 메모리 약 2.0 GB. 아래 추정표(8 vCPU 4–10분)보다 빠른 것은 CREPE tiny 채택·htdemucs(비 ft) 사용·Basic Pitch ONNX 덕분. 상세·비용 계산: [EVAL_REPORT_PHASE2 §5](EVAL_REPORT_PHASE2.md).

4분(240초) 스테레오 곡 기준:

| 단계 | GPU (T4 16GB / L4 24GB급) | CPU (8 vCPU) | VRAM |
|---|---|---|---|
| Demucs htdemucs | 10–25초 | 2–5분 | 3–7 GB (segment 조절로 축소 가능) |
| Demucs htdemucs_ft | 40–90초 | 8–20분 | 동일 |
| Basic Pitch (스템 2~3개) | 5–15초 | 20–60초 | <2 GB |
| Piano transcription | 10–20초 | 1–3분 | ~2–4 GB |
| torchcrepe (vocals, full model) | 5–15초 | 1–4분 (tiny 모델 시 단축) | ~1 GB |
| Beat/Key/Chord/Structure | 5–15초 | 10–40초 | — |
| 양자화/융합 | — | 2–10초 | — |
| **합계(기본 경로)** | **≈ 40–90초** | **≈ 4–10분** | 피크 ≈ 4–8 GB |
| 편곡(최적화) | — | 2–15초 | — |
| 렌더(PDF+오디오) | — | 10–40초 | — |

비용 (온디맨드 클라우드 가격은 공급자·지역별로 상이, 대략):
- T4급 GPU 시간당 약 $0.35–0.75 → 곡당 GPU 1~1.5분 → **곡당 약 $0.006~0.02** (유휴 시간·오토스케일 오버헤드 제외)
- 실제 비용은 GPU 유휴 비용이 지배. 초기 트래픽에서는 **CPU 워커 + 큐 대기**가 더 경제적일 수 있음 → 하이브리드: 기본 CPU, 유료 플랜/긴 대기 시 GPU.
- LLM: 편곡 1회 약 $0.1~0.3 (선택).
- 저장: 곡당 원본+스템 ≈ 100–300 MB(FLAC) → 스템은 7일 후 삭제(재생성 가능), 원본 30일.

**어떤 리소스도 오너 승인 없이 생성·결제하지 않는다.** Phase 1~8 개발은 로컬 Docker(CPU)로 진행, GPU 검증은 오너가 제공하는 환경에서만.

## 9. 라이선스 평가 (상용 서비스 관점)

| 구성요소 | 코드 라이선스 | 상용 SaaS 적합성 | 비고 |
|---|---|---|---|
| Demucs | MIT | ✅ 코드 / ⚠ 가중치 학습데이터 | MUSDB18 비상업 |
| Basic Pitch | Apache-2.0 | ✅ / ⚠ 학습데이터 혼재 | 가중치 명시적 Apache-2.0 배포 → 상대적 저위험 |
| MT3 | Apache-2.0 | ⚠ 체크포인트 라이선스 검증 필요 | |
| Kong piano | Apache-2.0 | ✅ 코드 / ⚠ MAESTRO(NC-SA) | |
| torchcrepe | MIT | ✅ | CREPE 학습데이터(MIR-1K 등) 검토 |
| Beat This! | MIT | ✅ 코드 / 가중치 검증 필요 | |
| madmom models | CC BY-NC-SA | ❌ | 제외 |
| Essentia | AGPL-3 | ❌ (상용 라이선스 별도 구매 시 가능) | 제외 |
| librosa | ISC | ✅ | |
| music21 | BSD-3 | ✅ | |
| pretty_midi / mido | MIT | ✅ | |
| OR-Tools | Apache-2.0 | ✅ | |
| Verovio | LGPL-3 | ✅ (동적 링크/별도 프로세스, 수정 시 소스 공개) | |
| OSMD | BSD-3 | ✅ | |
| FluidSynth | LGPL-2.1 | ✅ (동적 링크) | |
| MuseScore_General SoundFont | MIT | ✅ | 사용 전 배포본 라이선스 파일 재확인 |
| MuseScore CLI (대안 렌더러) | GPL-3 | ⚠ 별도 프로세스, 서버 사용은 배포가 아님 → 일반적으로 허용되나 법무 확인 | |
| ffmpeg | LGPL(빌드에 따라 GPL) | ✅ LGPL 빌드 사용 | |
| Redis 7.4+/8 | RSALv2/SSPL/AGPL(8) | ✅ 내부 사용 / Valkey 대체 가능 | 매니지드 재판매 아님 |
| MinIO | AGPL-3 | 로컬 개발만 | |

**핵심 리스크**: "가중치는 permissive로 배포되었지만 학습 데이터가 비상업 라이선스"인 경우의 법적 지위는 관할권별로 불확실하다. 대응:
1. Phase 0 종료 전 모델별 라이선스·학습데이터 매트릭스를 법무 검토(`models/manifest.yaml`에 기록).
2. 리스크 수용 결정은 오너가 문서로 승인.
3. 장기: 상업 이용 가능 데이터(자체 녹음, 라이선스 구매, 합성 데이터 — 기호 음악을 렌더링해 만든 학습셋)로 핵심 모델 재학습/파인튜닝 계획(Phase 10+).

## 10. 연구 트랙 (프로덕션과 분리)

| 과제 | 목표 | 판단 기준 |
|---|---|---|
| MT3/YourMT3 평가 | 소편성 악기별 채보 | 우리 평가셋에서 Basic Pitch 대비 onset F1 +0.1 이상 & 라이선스 클리어 |
| RoFormer 분리 | 보컬/베이스 분리 품질 | SDR +1 dB 이상, 라이선스 클리어 |
| 학습형 코드 인식 | WCSR 향상 | majmin 0.80+ |
| 합성 데이터 파이프라인 | 라이선스 클린 학습 데이터 | 기호 데이터(퍼블릭 도메인 악보) → 다양한 음색 렌더링 → 채보 모델 파인튜닝 |
| 편곡 품질 학습 평가기 | 자동 음악성 점수 | 전문가 평가와 상관 0.6+ |
