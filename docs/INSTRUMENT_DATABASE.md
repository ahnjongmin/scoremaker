# INSTRUMENT DATABASE

> 상태: Phase 0 초안 v0.1 · 2026-12-04
> 음높이 표기: 과학적 음높이(C4 = MIDI 60 = 가온다). 모든 값은 **실음(concert pitch)** 기준.
> 아래 수치는 표준 관현악법 문헌(Adler *The Study of Orchestration*, Rimsky-Korsakov, Piston 등)에서 일반적으로 통용되는 값을 바탕으로 한 **초기값**이며, Phase 3에서 현역 연주자 검토로 확정한다.

---

## 1. 설계 목표

- 악기 추가 = **데이터 추가**(YAML 파일 1개 + 선택적 규칙 플러그인). 코드 변경 최소화.
- 편곡 엔진과 검증 엔진이 **동일한 프로파일**을 사용(단일 진실 원천).
- 사용자 오버라이드: 편성 단위로 일부 필드 재정의 가능(예: "우리 첼로 연주자는 A4까지만").
- 버전 관리: 프로파일 변경 시 `version` 증가, 편곡 결과에 사용된 프로파일 사본을 스냅샷 저장.

## 2. 저장 방식

- 원천: `packages/orchestrator_core/instruments/data/*.yaml` (git 관리, 리뷰 대상)
- DB `instrument_definitions` 테이블로 시드(seed) — 관리자 UI/사용자 커스텀 프로파일은 DB에만.
- 로드 시 JSON Schema 검증 + 불변식 검사(min ≤ comfortable ≤ max 등).

## 3. 프로파일 스키마

```yaml
id: violin                       # 고유 키 (snake_case)
version: 1
family: strings_bowed            # strings_bowed | woodwind | brass | keyboard | percussion | voice | plucked
names: {en: Violin, ko: 바이올린}
abbrev: {en: Vln., ko: 바이올린}
midi_program: 41                 # GM 1-based (41 = Violin)
transposition:                   # 기보음 = 실음 + transposition (기보 시)
  chromatic: 0
  diatonic: 0
  octave_display: 0              # 기보 옥타브 변경(예: 피콜로 -1 → 실음보다 한 옥타브 낮게 기보)
clefs:
  default: treble
  allowed: [treble]
  switch_rules: []               # 비올라/첼로 참조
range:
  absolute: {min: 55, max: 103}        # G3 – G7
  professional: {min: 55, max: 100}    # G3 – E7
  comfortable_by_level:                # 난이도별 편안한 음역
    beginner:     {min: 55, max: 76}   # G3 – E5 (1st position + 약간)
    intermediate: {min: 55, max: 84}   # G3 – C6 (3rd–5th position)
    advanced:     {min: 55, max: 93}   # G3 – A6
    professional: {min: 55, max: 100}
  sweet_spot: {min: 62, max: 88}       # 음색적으로 가장 좋은 영역 (D4–E6)
polyphony:
  max_simultaneous: 4            # 물리적 최대 (4현 동시 — 사실상 아르페지오 코드)
  sustained_max: 2               # 지속 가능한 동시음 (더블스톱)
  by_level: {beginner: 1, intermediate: 2, advanced: 2, professional: 3}
strings:                          # 현악기 전용: 개방현 (낮은 순)
  open: [55, 62, 69, 76]          # G3 D4 A4 E5
  double_stop_rules: violin_double_stops_v1   # 규칙 플러그인 ID
techniques:
  available: [arco, pizzicato, tremolo, spiccato, staccato, legato, col_legno, sul_ponticello,
              sul_tasto, harmonic_natural, harmonic_artificial, con_sordino, double_stop, glissando, trill]
  by_level:
    beginner: [arco, pizzicato, legato, staccato]
    intermediate: [arco, pizzicato, legato, staccato, spiccato, tremolo, double_stop, trill, con_sordino]
    advanced: "*"
roles_suitable: [melody, countermelody, harmony_pad, harmony_rhythmic, arpeggio, inner_voice, doubling, fill]
idiom:
  max_leap_semitones: {beginner: 7, intermediate: 12, advanced: 19, professional: 24}
  fast_note_limit_bpm16th:       # 16분음표 연속 시 최대 템포(♩=)
    beginner: 80
    intermediate: 112
    advanced: 144
  breath: null                   # 관악기만
  bowing_hint: true              # 이음줄/활 방향 힌트 생성
  idiomatic_keys_bonus: [G, D, A, C, F, E]    # 키 추천 가중치 (개방현 공명)
  difficult_keys_penalty: [Gb, Db, Cb]
notation:
  staves: 1
  ledger_line_limit: {beginner: 2, intermediate: 4, advanced: 6}  # 이 이상이면 8va 고려
  ottava_allowed: {beginner: false, intermediate: false, advanced: true}
rendering:
  soundfont_preset: {bank: 0, program: 40}   # 0-based (FluidSynth)
  pizz_program: 45
# ---- v2 (Phase 3) 추가 필드 ----
rhythm:                          # 필수. 음역만으로 연주 가능성을 판단하지 않기 위한 리듬 한계
  min_note_beats: {beginner: 0.5, intermediate: 0.25, advanced: 0.125, professional: 0.125}  # 최소 음가(박)
  max_notes_per_second: {beginner: 4, intermediate: 7, advanced: 10, professional: 12}
section: {divisi: true}          # 2인 이상일 때 divisi 분할 허용 여부 (피아노·기타 false)
fretted: null                    # 기타/베이스: {frets: 19, max_fret_span: {beginner: 3, ...}}
```

검증기(pydantic) 추가 불변식: 목관·금관·성악은 `idiom.breath` 필수, `fretted`는 `strings` 필수, 건반은 `notation.staves = 2`.
파생 속성: `is_monophonic`(sustained_max == 1), `written_range`(기보 음역 = 실음 − chromatic − 12·octave_display).
API `GET /instruments`는 악보 순서(목관→금관→성악→기타/베이스→피아노→현)로 정렬하고 `written_range`, `monophonic`을 함께 반환한다.

### 3.1 사용자 설정(편성 단위 Ensemble Member) 필드와의 매핑

| PRD 요구 필드 | 프로파일 필드 | 사용자 오버라이드 |
|---|---|---|
| Instrument Type | `id` | 선택 |
| Number of Players | (ensemble) `players` | ✅ — 2명 이상이면 divisi/분할 파트 생성 가능 |
| Minimum / Maximum Pitch | `range.absolute` | ✅ (프로파일 범위 내로 축소만 허용, 확장 시 경고) |
| Comfortable Range | `range.comfortable_by_level[level]` | ✅ |
| Difficulty Level | `level` → by_level 값 선택 | ✅ |
| Maximum Simultaneous Notes | `polyphony.by_level[level]` | ✅ (≤ max_simultaneous) |
| Playing Techniques | `techniques.by_level[level]` | ✅ 허용/금지 목록 |
| Musical Role | `roles_suitable` | ✅ 고정 역할 지정(제약) |
| Transposition Rules | `transposition`, `clefs` | 관리자만(악기 특성), 키 변경은 편곡 설정 |

## 4. 초기 지원 악기 프로파일 (요약)

| 항목 | Violin | Viola | Cello | Flute (C) | Piano |
|---|---|---|---|---|---|
| GM program (1-based) | 41 | 42 | 43 | 74 | 1 |
| 절대 음역 | G3–G7 (55–103) | C3–E6 (48–88) | C2–C6 (36–84) | C4–D7 (60–98) *B3(59) with B-foot* | A0–C8 (21–108) |
| 실용(프로) 음역 | G3–E7 | C3–C6(84) | C2–A5(81) | C4–C7(96) | 전체 |
| 초급 편안 음역 | G3–E5 (55–76) | C3–A4 (48–69) | C2–D4 (36–62) | D4–G5 (62–79) | C2–C6 (손 위치 제약 우선) |
| 중급 편안 음역 | G3–C6 (55–84) | C3–D5 (48–74) | C2–A4 (36–69) | C4–A6 (60–93) | A0–C8 |
| 개방현 | G3 D4 A4 E5 | C3 G3 D4 A4 | C2 G2 D3 A3 | — | — |
| 기보 | 높은음자리 | 가온음자리(고음역 높은음자리) | 낮은음자리(→테너→높은음) | 높은음자리 | 대보표 |
| 이조 | 없음 | 없음 | 없음 | 없음 | 없음 |
| 지속 동시음 | 2 (더블스톱) | 2 | 2 | **1 (단선율)** | 손당 최대 5, 합 10 |
| 기본 역할 | 멜로디/대선율/화성 | 내성/화성/대선율 | 베이스/멜로디(테너 음역) | 멜로디/대선율/고음 장식 | 화성/베이스/멜로디/리듬 |
| 특수 제약 | 더블스톱 현 인접성 | 동일 | 동일, 엄지 포지션(고급) | 호흡: 최대 프레이즈 길이, 최저음역 음량 약함, 고음역 pp 어려움 | 손 뻗기(span) ≤ 9도(초급 8도), 손 교차 제한 |

### 4.0 Phase 3 추가 악기 (v1, 실음 기준 MIDI)

| id | 이름 | 절대 음역 | 이조(chromatic) | 단/다성 | 비고 |
|---|---|---|---|---|---|
| double_bass | 더블베이스 | 28–67 | −12 (한 옥타브 높게 기보) | 2 | 낮은음자리 |
| electric_bass | 일렉 베이스 | 28–63 | −12 | 2 | 20프렛 |
| acoustic_guitar | 어쿠스틱 기타 | 40–83 | −12 | 최대 6 | 19프렛, 코드 폼 span 제한, divisi 없음 |
| oboe | 오보에 | 58–93 | 0 | 단선율 | 호흡 |
| clarinet_bb | 클라리넷 B♭ | 50–94 | −2 | 단선율 | 호흡 |
| alto_sax | 알토 색소폰 E♭ | 49–84 | −9 | 단선율 | 호흡 |
| tenor_sax | 테너 색소폰 B♭ | 44–79 | −14 | 단선율 | 호흡 |
| horn_f | 호른 F | 35–77 | −7 | 단선율 | 호흡 |
| trumpet_bb | 트럼펫 B♭ | 52–84 | −2 | 단선율 | 호흡 |
| trombone | 트롬본 | 40–77 | 0 | 단선율 | 낮은음자리 |
| voice_soprano / alto / tenor / bass | 성악 SATB | 58–86 / 53–79 / 46–74 / 38–67 | 0 / 0 / −12(옥타브 높은음자리) / 0 | 단선율 | 호흡 |

음역 값은 표준 관현악법 문헌의 일반 값을 사용했고, 난이도별 편안 음역은 보수적으로 설정했다. **실제 아마추어 연주자 데이터로 보정되지 않았다** — 사용자는 편성 화면에서 음역을 직접 축소할 수 있다.

### 4.1 Clef 전환 규칙

```yaml
viola:
  clefs: {default: alto, allowed: [alto, treble],
          switch_rules: [{to: treble, when_sustained_above: 79, min_duration_beats: 4},
                         {to: alto,   when_below: 74}]}
cello:
  clefs: {default: bass, allowed: [bass, tenor, treble],
          switch_rules: [{to: tenor,  when_sustained_above: 64, min_duration_beats: 4},
                         {to: treble, when_sustained_above: 76, level_min: advanced},
                         {to: bass,   when_below: 60}]}
```
히스테리시스(hysteresis)를 적용해 음자리표가 잦게 바뀌지 않도록 한다(최소 1마디 유지).

### 4.2 Flute 호흡 모델

```yaml
breath:
  max_phrase_seconds: {beginner: 4, intermediate: 7, advanced: 10}   # 템포 무관 실제 시간
  min_breath_gap_beats: 0.5      # 호흡용 쉼표 최소 길이 (또는 짧은 음 단축)
  dynamic_constraints:
    - {pitch_below: 64, max_dynamic: mf}    # 최저음역은 큰 소리 어려움
    - {pitch_above: 93, min_dynamic: mf}    # 최고음역 pp 어려움
```
→ 편곡 엔진은 긴 멜로디를 플루트에 배정할 때 프레이즈 경계에 호흡 지점을 삽입하거나 다른 악기와 교대 배정.

### 4.3 Piano 손 배분 모델

- 두 개의 스태프 = 두 손. 각 손: 동시음 ≤ 5, span ≤ `hand_span_semitones` {beginner: 12(옥타브), intermediate: 14(9도), advanced: 16(10도)}.
- 손 배분은 DP로 결정: 시점마다 음 집합을 LH/RH로 분할, 비용 = span 초과 + 손 이동량 + 교차 + 중앙(C4) 기준 선호.
- 빠른 반복음·도약 템포 제한, 페달 표기(화성 변화 시점마다 리페달) 자동 생성.

## 5. 현악 더블스톱 규칙 (violin_double_stops_v1 등)

- 동시 2음은 **서로 다른 인접 두 현**에서 연주 가능해야 함. 각 음에 대해 가능한 현 집합을 계산(현 개방음 ≤ pitch ≤ 개방음 + 포지션 상한).
- 두 음 사이 음정 제한(같은 손 운지): 일반적으로 2도~옥타브는 가능, 1음이 개방현이면 쉬움. 10도 이상 불가(손 크기, 첼로는 6도 이상 어려움).
- 난이도 가중: 개방현 포함(쉬움) < 3·6도 < 옥타브 < 4·5도(완전 5도는 한 손가락 바닥 — 음정 어려움) < 2도·7도.
- 3·4음 화음: `arpeggiated chord`로만 허용(아래 2음→위 2음), sustain 금지. 초·중급 금지.
- 첼로는 손 뻗기가 커서 더블스톱 음정 제한을 더 엄격히(6도 초과 고급).

이 규칙들은 `instruments/rules/strings.py`에 구현, 프로파일에서 ID로 참조.

## 6. Validation Rule 카탈로그 (악기 DB 기반)

| Rule ID | 검사 내용 | 심각도 | 자동 수정 |
|---|---|---|---|
| RANGE_ABSOLUTE | 절대 음역 밖 | ERROR | 옥타브 이동(화성 문맥 유지) |
| RANGE_COMFORT | 레벨별 편안 음역 밖 (지속 시간 가중) | WARNING | 옥타브 이동 제안 |
| POLYPHONY_MAX | 동시음 수 초과 | ERROR | 하위 우선순위 음 제거/다른 파트로 이동 |
| DOUBLE_STOP_INVALID | 현 조합 불가 / 음정 불가 | ERROR | 음 제거 또는 옥타브 변경 |
| PIANO_SPAN | 한 손 span 초과 | ERROR | 손 재배분 → 실패 시 음 제거/아르페지오 |
| LEAP_EXCESSIVE | 레벨별 최대 도약 초과 | WARNING (빠른 템포 시 ERROR) | 옥타브 조정 |
| TECHNIQUE_NOT_ALLOWED | 레벨/사용자 금지 주법 | ERROR | 주법 제거 |
| FAST_PASSAGE | 템포×음가 기준 속도 한계 초과 | WARNING | 리듬 단순화 제안 |
| BREATH_REQUIRED | 플루트 프레이즈 최대 길이 초과 | WARNING | 호흡 쉼표 삽입 |
| DYNAMIC_REGISTER | 음역-다이내믹 불일치 | INFO | — |
| LEDGER_LINES | 덧줄 과다 → 8va/음자리표 | INFO | 기보 조정 |
| VOICE_CROSSING | 성부 교차(스타일 의존) | INFO/WARNING | — |
| PARALLEL_PERFECT | 외성 병행 5/8도 (classical 스타일만) | WARNING | 보이싱 재최적화 |
| MEASURE_DURATION | 마디 길이 합 불일치 | ERROR | 구조 버그 → 엔진 실패 처리 |
| UNISON_COLLISION | 같은 음을 서로 다른 파트가 의도 없이 중복(역할 doubling이 아님) | INFO | — |

## 7. 확장 로드맵

| 단계 | 악기 | 추가 필요 기능 |
|---|---|---|
| MVP | Violin, Viola, Cello, Flute, Piano | — |
| Phase 3 (완료) | Double Bass, E.Bass, Ac.Guitar, Oboe, Clarinet B♭, Alto/Tenor Sax, Horn F, Trumpet B♭, Trombone, Voice S/A/T/B | 이조 출력, 호흡, 프렛 span |
| +1 (남음) | Double Bass(기보 옥타브 −1: 실음보다 한 옥타브 높게 기보), Oboe, Clarinet in B♭(chromatic −2 → 기보 +2), Bassoon, Alto Sax(E♭) | **이조 출력 경로 실제 사용**, 리드 악기 호흡 |
| +2 | Horn in F, Trumpet in B♭, Trombone, Tuba | 금관 음역/지구력(endurance) 모델 |
| +3 | Classical Guitar, Harp | 코드 폼/페달 규칙 플러그인 |
| +4 | Voice (SATB) | 가사, 음역 성부별 |

이조 악기 공식: **기보음(written) = 실음(concert) − transposition.chromatic**. 예: 클라리넷 B♭ `chromatic: -2` → 실음 B♭3(58)은 기보 C4(60). 이 공식은 `test_transposing_instruments_written_pitch`로 고정되어 있다.

## 8. 키 추천 알고리즘 (Key Preservation = off)

```
score(key) = Σ_parts [ range_fit(part, transposed_notes) × w_range
                     + idiom_bonus(part.instrument, key) × w_idiom ]
            − |transposition| × w_distance
```
- `range_fit`: 이조 후 음표가 편안 음역에 들어가는 비율(지속시간 가중).
- 후보: 원키 ±6반음. 결과는 상위 3개를 근거와 함께 사용자에게 제시.
