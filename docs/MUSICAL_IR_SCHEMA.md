# MUSICAL IR SCHEMA — Musical Intermediate Representation v1

> 상태: Phase 0 초안 v0.1 · 2026-12-04 · 구현: `packages/orchestrator_core/ir` (Pydantic v2) → JSON Schema 생성(`packages/schemas/ir.v1.schema.json`) → TS 타입 생성

---

## 1. 왜 자체 IR인가

| 요구 | MIDI | MusicXML | 자체 IR |
|---|---|---|---|
| 연주 시간(초)과 기보 시간(박/마디) 동시 보유 | 틱만 | 기보만 | ✅ |
| 음표별 confidence / source / provenance | ❌ | ❌ | ✅ |
| 코드·섹션·역할 등 분석 주석 | 제한적(메타 이벤트) | 코드 심볼만 | ✅ |
| 편곡 추적(이 음표는 원곡 어떤 음표에서 왔나) | ❌ | ❌ | ✅ |
| 이명동음 철자(C# vs Db) | ❌ | ✅ | ✅ |
| 비파괴 버전 관리·diff | 어려움 | 장황 | ✅(id 기반) |

## 2. 설계 원칙

1. **두 개의 시간축**: 모든 시간 이벤트는 `time_s`(연주 시간, 초, float)와 `pos`(기보 위치, 유리수 박)를 가질 수 있다. 분석 직후 IR은 `time_s`만, 양자화 후 `pos`가 채워진다. 둘 사이 변환은 `tempo_map`으로 결정된다.
2. **유리수 박 위치**: 기보 위치·길이는 `Fraction`(분자/분모) — 셋잇단(1/3) 등 부동소수 오차 제거. JSON에서는 `"pos": [7, 2]`(= 3.5박) 또는 문자열 `"7/2"`. 기준 단위는 **4분음표 = 1**.
3. **불변 ID**: 모든 노드에 `id`(ULID). 편곡/교정은 새 버전을 만들되 ID로 출처 추적.
4. **레이어 구조**: IR 문서는 `stage`로 구분된다.
   - `analysis` — 분석 결과(원곡 이해). 악기 = 원곡 소스(stem) 기준.
   - `arranged` — 편곡 결과. 악기 = 목표 편성 파트.
5. **신뢰도는 선택이 아니라 필수**: 분석 단계에서 생성된 모든 이벤트는 `confidence ∈ [0,1]`와 `source`를 가진다. 사용자가 확정한 값은 `confidence=1.0, source.kind="user"`.
6. **스키마 버전**: 최상위 `schema_version: "1.0.0"`(semver). 마이너 = 하위호환 필드 추가, 메이저 = 마이그레이션 함수 필수(`ir/migrations/`).

## 3. 최상위 구조

```
IRDocument
├── schema_version, id, stage, created_at
├── provenance            (생성 파이프라인 정보)
├── global
│   ├── duration_s
│   ├── tempo_map[]       (TempoEvent)
│   ├── beat_grid[]       (Beat)            — analysis 단계 필수
│   ├── time_signatures[] (TimeSignatureEvent)
│   ├── key_map[]         (KeyEvent)
│   ├── measures[]        (Measure)         — quantized 이후
│   ├── sections[]        (Section)
│   └── chords[]          (ChordEvent)
├── parts[]               (Part)
│   └── voices[]          (Voice)
│       └── events[]      (Note | Rest | ChordNoteGroup)
├── layers[]              (MusicalLayer: melody/bass/harmony/... 분석 레이어 참조)
└── arrangement?          (ArrangementMetadata — stage=arranged일 때)
```

## 4. 타입 정의 (Pydantic 의사코드)

```python
Rational = tuple[int, int]            # (num, den), den > 0, 기약분수 정규화
Confidence = Annotated[float, Field(ge=0, le=1)]
ULID = str

class Source(BaseModel):
    kind: Literal["model", "algorithm", "user", "symbolic_import", "arranger", "mock"]
    adapter: str | None               # "basic_pitch", "demucs.htdemucs_ft", "chord.hmm_v1"
    adapter_version: str | None
    stem: StemKind | None             # "vocals"|"bass"|"drums"|"other"|"piano"|"guitar"|"mix"
    execution_mode: Literal["production", "mock", "fallback"]
    run_id: ULID | None               # analysis_runs.id

class Provenance(BaseModel):
    pipeline_version: str             # "analysis-pipeline 0.3.0"
    input_sha256: str
    input_kind: Literal["audio", "midi", "musicxml"]
    input_class: Literal["solo_piano","monophonic","vocal_with_accomp","small_ensemble","large_ensemble","unknown"] | None
    adapters: list[AdapterRun]        # name, version, execution_mode, degraded, fallback_from, duration_ms, params_hash
    execution_mode: Literal["production", "mock", "mixed"]   # mixed = 하나라도 mock이면 UI 경고
    seed: int | None
    settings_hash: str | None

class TempoEvent(BaseModel):
    time_s: float
    pos: Rational | None
    bpm: float                        # 4분음표 기준
    curve: Literal["step", "linear"] = "step"   # linear = accel/rit 구간
    confidence: Confidence
    source: Source

class Beat(BaseModel):
    time_s: float
    is_downbeat: bool
    beat_in_bar: int | None
    confidence: Confidence

class TimeSignatureEvent(BaseModel):
    measure_index: int | None         # quantized 이후
    time_s: float
    numerator: int; denominator: int  # 4/4, 6/8, 3/4...
    confidence: Confidence; source: Source

class KeyEvent(BaseModel):
    time_s: float; pos: Rational | None
    tonic: PitchClassName             # "C","C#","Db",... (철자 유지)
    mode: Literal["major","minor","dorian","mixolydian","other"]
    fifths: int                       # -7..7, 조표
    confidence: Confidence; source: Source
    alternatives: list[tuple[str, float]] = []   # [("A minor", 0.31)]

class Measure(BaseModel):
    index: int                        # 0-based
    number: str                       # 표시 번호 ("1", "12a", pickup="0")
    start_pos: Rational               # 곡 처음부터 누적 박
    length: Rational                  # 박표에 따른 공칭 길이 (pickup은 짧을 수 있음)
    start_s: float; end_s: float
    is_pickup: bool = False
    barline_end: Literal["regular","double","final","repeat_end"] = "regular"

class Section(BaseModel):
    id: ULID
    label: str                        # "A", "Verse 1", "Chorus"
    function: Literal["intro","verse","prechorus","chorus","bridge","interlude","outro","A","B","C","other"]
    start_measure: int; end_measure: int     # inclusive / exclusive
    start_s: float; end_s: float
    similarity_group: str | None      # 반복 섹션 묶음 ("chorus" 2회 등장 시 동일 그룹)
    confidence: Confidence; source: Source

class ChordEvent(BaseModel):
    id: ULID
    time_s: float; end_s: float
    pos: Rational | None; duration: Rational | None
    root: PitchClassName | None       # None = N.C.
    quality: str                      # "maj","min","7","maj7","min7","dim","hdim7","aug","sus4","sus2","6","9"...
    bass: PitchClassName | None       # 전위(slash chord)
    extensions: list[str] = []        # ["b9","#11"]
    roman: str | None                 # "V7/V" (키 컨텍스트 분석 결과)
    function: Literal["T","S","D","other"] | None
    confidence: Confidence; source: Source
    alternatives: list[tuple[str, float]] = []

class Pitch(BaseModel):
    midi: int                         # 0..127, 실제 음(concert pitch)
    step: Literal["C","D","E","F","G","A","B"] | None   # 철자 (quantized/spelled 이후)
    alter: int | None                 # -2..2
    octave: int | None
    cents: float = 0.0                # 분석 단계 미세 편차(비브라토 평균) — export 시 무시

class Note(BaseModel):
    type: Literal["note"] = "note"
    id: ULID
    pitch: Pitch
    # 연주 시간
    start_s: float; duration_s: float
    # 기보 시간 (quantized 이후)
    pos: Rational | None; duration: Rational | None
    tuplet: TupletRef | None
    tie_next: bool = False; tie_prev: bool = False
    velocity: int = 80                # 1..127
    voice: int = 1                    # 파트 내 성부 번호
    role: MusicalRole | None
    chord_id: ULID | None             # 이 시점의 ChordEvent
    chord_tone: Literal["root","3rd","5th","7th","tension","non_chord"] | None
    confidence: Confidence
    confidence_detail: ConfidenceDetail | None
    source: Source
    articulations: list[Articulation] = []   # staccato, accent, tenuto, marcato
    technique: list[Technique] = []          # pizz, arco, harmonic, flutter, pedal_down...
    dynamics: str | None                     # "mf" (구간 시작 지점에만)
    pitch_bend: list[tuple[float, float]] | None   # (t_s, semitones) 분석 원본, export 선택적
    origin: NoteOrigin | None                # 편곡 추적 (stage=arranged)
    flags: list[str] = []                    # "low_confidence", "user_edited", "auto_fixed:range"

class Rest(BaseModel):
    type: Literal["rest"] = "rest"
    id: ULID; voice: int
    pos: Rational; duration: Rational
    start_s: float | None = None; duration_s: float | None = None
    measure_rest: bool = False

class ConfidenceDetail(BaseModel):
    model_prob: float | None          # 모델 원 출력(onset/frame 확률 평균)
    separation_quality: float | None  # 스템 품질 추정치 (§7)
    agreement: float | None           # 복수 모델/스템 간 일치도
    harmonic_fit: float | None        # 코드/키와의 적합도
    duration_stability: float | None
    calibrated: bool                  # 평가셋으로 보정(calibration)된 값인지

class NoteOrigin(BaseModel):
    source_note_ids: list[ULID]       # 분석 IR의 원 음표(0개 = 새로 생성)
    operation: Literal["copy","octave_shift","split","merge","revoice","generated_texture",
                       "generated_counterline","simplified","transposed","auto_fix"]
    octave_shift: int = 0
    generator: str | None             # "texture.arpeggio_v1", "counterline.species_v1"
    plan_ref: str | None              # ArrangementPlan 내 지시 ID

class Voice(BaseModel):
    id: ULID; number: int
    role: MusicalRole | None
    events: list[Note | Rest]         # 시간순 정렬 불변식

class Part(BaseModel):
    id: ULID
    name: str                         # "Violin I", "Stem: vocals"
    instrument_id: str | None         # INSTRUMENT_DATABASE의 id ("violin") — arranged에서 필수
    player_index: int | None          # 같은 악기 복수 연주자일 때 (Violin I=1, II=2)
    divisi: int | None                # 파트 내 분할 수
    staves: int = 1                   # 피아노 = 2
    clef_plan: list[ClefChange] = []
    transposition: Transposition | None   # {chromatic: -2, diatonic: -1, octave: 0}
    source_stem: StemKind | None      # analysis 단계: 어떤 스템에서 왔나
    voices: list[Voice]
    midi_program: int | None

class MusicalLayer(BaseModel):         # 분석 레이어(악기 독립적 의미 단위)
    id: ULID
    kind: Literal["melody","countermelody","bass","harmony","inner_voice","rhythm","percussion","pad"]
    note_ids: list[ULID]              # parts 내 음표 참조
    confidence: Confidence
    source: Source

MusicalRole = Literal["melody","countermelody","bass","harmony_pad","harmony_rhythmic",
                      "arpeggio","inner_voice","doubling","fill","rest"]
```

## 5. ArrangementMetadata (stage = arranged)

> **Phase 3 구현 메모:** 실제 모델은 `ir/models.py`의 `ArrangementMetadata`. 설계와 다른 점 —
> `plan_source`에 `"rules+user"`(사용자 역할 수정) 추가, `llm`은 항상 없음(D-006), `mode`에 `preservation_skeleton` 포함,
> `source_kind`(analysis/oracle) 추가. `Part`에 `member_id`·`roles_by_section`, `Note`에 `staff`와 `origin: NoteOrigin`
> (`op`: copy/transposed/octave_shift/moved/simplified/generated_*, `source_note_ids`, `generator`)이 추가되어
> stage=arranged에서는 모든 음표에 출처가 필수(불변식). `ArrangementPlan.sections[].assignments[].part_id`는 편성 순서 인덱스("0", "1", …)이고
> 구간은 `section_index`로 참조하며, 건반 악기는 `staff_roles: [오른손, 왼손]`을 가진다.

```python
class ArrangementMetadata(BaseModel):
    analysis_ir_id: ULID; analysis_ir_version: int
    mode: Literal["preservation", "rearrangement"]
    engine_version: str               # "arrange-engine 0.4.2"
    settings: ArrangementSettingsSnapshot   # 모드, 스타일, 난이도, fidelity, key/tempo 보존, 제약
    ensemble: EnsembleSnapshot              # 해석 완료된 악기 프로파일 사본(재현성)
    plan: ArrangementPlan                   # 전략 계층 결과 (LLM 또는 규칙)
    plan_source: Literal["llm", "rules", "llm+rules"]
    llm: LLMCallRecord | None               # model, request_id, tokens, latency, prompt_hash (프롬프트 원문은 저장 정책에 따름)
    transposition_semitones: int            # 키 변경 시
    tempo_scale: float                      # 템포 변경 시
    validation_report_id: ULID | None
    fidelity_metrics: FidelityMetrics       # §6
    seed: int
```

### ArrangementPlan (LLM/규칙 출력 계약)

```json
{
  "plan_version": "1.0",
  "global": {
    "target_key": {"tonic": "D", "mode": "major"},
    "style": "classical_chamber",
    "texture_density": 0.6
  },
  "sections": [
    {
      "section_id": "01J…",
      "intent": "intro, soft, sparse",
      "dynamics": "p",
      "assignments": [
        {"part_id": "vln1", "role": "melody", "octave_pref": 0},
        {"part_id": "vln2", "role": "harmony_rhythmic", "pattern": "repeated_eighths"},
        {"part_id": "vla",  "role": "inner_voice"},
        {"part_id": "vc",   "role": "bass", "pattern": "root_fifth_half"},
        {"part_id": "pno",  "role": "rest"}
      ],
      "counterline": {"part_id": "vla", "enable": false},
      "notes": "Chorus 2 should build from Chorus 1"
    }
  ],
  "constraints_applied": ["melody_locked:vln1"]
}
```
허용 `role`, `pattern`, `style` 값은 enum으로 고정 → LLM이 스키마 밖 값을 만들면 검증 실패 → 규칙 전략 값으로 대체.

## 6. Fidelity Metrics (원곡 유사도 측정)

편곡 결과가 원곡을 얼마나 보존했는지 **측정**하여 저장하고, Mode B의 `original_fidelity` 설정이 실제로 반영되었는지 검증하는 데 쓴다.

| 메트릭 | 정의 |
|---|---|
| `melody_pitch_preservation` | 원 멜로디 음표 중 편곡 내 동일 pitch class & onset(±1/16박)으로 존재하는 비율 |
| `melody_contour_similarity` | 멜로디 윤곽(음정 방향 시퀀스) 편집거리 기반 유사도 |
| `harmony_preservation` | 박 단위 코드 루트+품질 일치율 (편곡 결과를 재분석해 비교) |
| `rhythm_similarity` | 온셋 그리드 Jaccard (마디 단위 평균) |
| `structure_preservation` | 섹션 경계·길이 보존 여부 |
| `note_retention` (Mode A) | 원곡 음표 중 편곡에 (옥타브 허용) 유지된 비율, 삭제 사유별 분해 |

## 7. 신뢰도(Confidence) 모델

음표 confidence는 단일 모델 확률이 아니라 다음의 결합이다(초기: 가중 로지스틱 결합, 평가셋으로 보정).

```
logit(c) = w0 + w1·logit(model_prob)
              + w2·separation_quality(stem)
              + w3·agreement            (다른 스템/모델에서도 검출되었는가)
              + w4·harmonic_fit         (코드톤/스케일톤 여부)
              + w5·duration_stability   (너무 짧은 음 = 낮음)
              − w6·octave_ambiguity     (배음 오검출 의심)
```

- **보정(Calibration)**: 평가셋에서 Isotonic regression으로 "confidence 0.8 → 실제 정답률 ≈ 80%"가 되도록 보정. 보정되지 않은 값은 `calibrated=false`로 표시하고 UI에서 "상대적 지표"로만 표기.
- 구간 confidence: 마디·섹션별 평균 및 최소값을 집계해 UI 히트맵 제공.
- 임계값: `c < 0.4` → `low_confidence` 플래그, Mode A에서 저신뢰 음표는 기본적으로 **사용자 검토 대상**으로 하이라이트(자동 삭제하지 않음).

## 8. 불변식(Invariants) — 검증기로 강제

1. 각 Voice의 events는 `pos`(또는 `start_s`) 기준 정렬, 겹침 없음(동일 voice 내 화음은 `ChordNoteGroup`으로 묶음).
2. quantized 이후 각 Voice의 마디 내 이벤트 길이 합 = `Measure.length` (Rest로 채움).
3. tie는 같은 pitch, 인접 이벤트 간에만.
4. `tempo_map`은 time_s 오름차순, 첫 이벤트 time_s=0.
5. `stage=arranged` → 모든 Part에 `instrument_id` 존재, 모든 Note에 `origin`.
6. `provenance.execution_mode == "mock"`인 IR은 production 환경에서 저장 거부.
7. `pos`/`duration` 유리수는 기약분수, 분모 ≤ 96(64분음표 셋잇단까지).

## 9. 직렬화 & 저장

- 정식 형식: JSON(UTF-8), 저장 시 zstd 압축 (`.ir.json.zst`). 4분 곡, 음표 5천 개 ≈ 1.5–3 MB raw, 압축 후 ≈ 200–400 KB.
- 정규화 직렬화(canonical JSON: 정렬된 키) → sha256 = 콘텐츠 해시(캐시·중복 제거).
- 프론트 전송: 편집에 필요한 뷰(마디 범위 slice)만 API로 제공 + 전체 다운로드.
- Diff/Patch: 사용자 교정은 JSON Patch(RFC 6902) 형태 `ir_edits` 기록 → 새 버전 생성. 교정 이력은 모델 개선 데이터로 활용(동의 시).

## 10. 변환 매핑

| IR | MusicXML | MIDI |
|---|---|---|
| Part | `<score-part>`/`<part>` | Track |
| Voice | `<voice>` | (병합) |
| Note.pitch.step/alter/octave | `<pitch>` | note number (midi) |
| pos/duration | `<duration>` (divisions = LCM of denominators × ... ) | ticks (PPQ 480 또는 분모 LCM 기반) |
| tuplet | `<time-modification>`, `<tuplet>` | 시간만 |
| ChordEvent | `<harmony>` (옵션) | 마커 메타 이벤트 |
| Section | `<rehearsal>` 문자 | Marker |
| KeyEvent | `<key><fifths>` | Key Signature 메타 |
| TempoEvent | `<sound tempo>` + `<metronome>` | Set Tempo 메타 |
| technique pizz/arco | `<technical>`/텍스트 | Program change(pizz=45) 또는 keyswitch 미사용 |
| Transposition | `<transpose>` | 실제음 그대로 (MIDI는 concert pitch) |
| confidence/source/origin | 미출력 (IR 전용) — 옵션으로 `<miscellaneous>` | 미출력 |

## 11. 예시 (요약)

```json
{
  "schema_version": "1.0.0",
  "id": "01JEX4…",
  "stage": "analysis",
  "provenance": {"pipeline_version": "0.1.0", "input_kind": "audio", "input_class": "vocal_with_accomp",
                 "execution_mode": "production", "adapters": [{"name":"demucs.htdemucs_ft","version":"4.0.1","execution_mode":"production"}]},
  "global": {
    "duration_s": 212.4,
    "tempo_map": [{"time_s": 0.0, "bpm": 92.1, "curve": "step", "confidence": 0.88, "source": {"kind":"model","adapter":"beat_this","execution_mode":"production"}}],
    "time_signatures": [{"time_s": 0.41, "numerator": 4, "denominator": 4, "confidence": 0.93, "source": {"kind":"algorithm","adapter":"meter_v1","execution_mode":"production"}}],
    "key_map": [{"time_s": 0.0, "tonic": "Eb", "mode": "major", "fifths": -3, "confidence": 0.74, "alternatives": [["C minor", 0.18]], "source": {"kind":"algorithm","adapter":"key.ks_hmm_v1","execution_mode":"production"}}],
    "chords": [{"id":"01JC…","time_s": 0.41, "end_s": 2.97, "root":"Eb","quality":"maj","bass":null, "confidence":0.81, "source":{"kind":"algorithm","adapter":"chord.hmm_v1","execution_mode":"production"}}]
  },
  "parts": [{"id":"p_voc","name":"Stem: vocals","source_stem":"vocals","voices":[{"id":"v1","number":1,"events":[
     {"type":"note","id":"n1","pitch":{"midi":70,"cents":-12},"start_s":3.02,"duration_s":0.31,"velocity":74,"voice":1,
      "confidence":0.86,"source":{"kind":"model","adapter":"torchcrepe","stem":"vocals","execution_mode":"production"}}]}]}],
  "layers": [{"id":"L_mel","kind":"melody","note_ids":["n1"],"confidence":0.84,"source":{"kind":"algorithm","adapter":"melody_select_v1","execution_mode":"production"}}]
}
```
