# API SPEC — REST API v1

> 상태: Phase 0 초안 v0.1 · 2026-12-04
> 정식 계약은 FastAPI가 생성하는 OpenAPI 3.1(`/api/v1/openapi.json`)이며, 이 문서는 설계 기준이다. 프론트 클라이언트는 openapi-typescript로 생성.

---

## 1. 공통 규약

- Base URL: `/api/v1`
- 인증: `Authorization: Bearer <JWT>` 또는 httpOnly 쿠키 `sm_access`(+ 변경 요청 시 `X-CSRF-Token`) — D-007. `/health`, `/auth/*` 제외
- 콘텐츠: `application/json; charset=utf-8`
- ID: UUID 문자열
- 시간: RFC 3339 UTC
- 페이지네이션: 커서 방식 `?limit=20&cursor=<opaque>` → `{ "items": [...], "next_cursor": "..." | null }`
- 멱등성: 작업 생성 POST는 `Idempotency-Key` 헤더 지원(24h)
- 레이트 리밋: `429` + `Retry-After`. 헤더 `RateLimit-Limit/Remaining/Reset`
- 오류: RFC 9457 Problem Details

```json
{
  "type": "https://scoremaker.app/errors/quota-exceeded",
  "title": "Monthly analysis quota exceeded",
  "status": 402,
  "code": "QUOTA_EXCEEDED",
  "detail": "You have used 3600 of 3600 analysis seconds this month.",
  "instance": "/api/v1/analyses",
  "request_id": "01JEX…"
}
```

| code | HTTP | 의미 |
|---|---|---|
| `VALIDATION_ERROR` | 422 | 요청 스키마 오류 (`errors[]` 필드별) |
| `UNAUTHENTICATED` | 401 | |
| `FORBIDDEN` / `NOT_FOUND` | 403/404 | 타인 리소스는 404로 응답(존재 은닉) |
| `FILE_TOO_LARGE` / `DURATION_TOO_LONG` / `UNSUPPORTED_FORMAT` / `CORRUPT_FILE` | 413/422 | 업로드 검증 |
| `QUOTA_EXCEEDED` | 402 | |
| `CONFLICT` | 409 | 상태 전이 불가(예: 분석 미완료 상태에서 편곡) |
| `MOCK_NOT_ALLOWED` | 409 | 프로덕션에서 mock 결과 사용 시도 |
| `JOB_FAILED` | 200 (job 객체 내부) | 작업 실패는 job 상태로 표현 |

## 2. 리소스 개요

```
/health                                   GET
/me                                       GET, PATCH
/projects                                 GET, POST
/projects/{pid}                           GET, PATCH, DELETE
/projects/{pid}/assets                    POST (업로드 세션 생성), GET
/assets/{aid}                             GET, DELETE
/assets/{aid}/complete                    POST (업로드 완료 통지 → 검증 시작)
/assets/{aid}/analyses                    POST (분석 시작), GET
/analyses/{anid}                          GET
/analyses/{anid}/versions                 GET
/analyses/{anid}/versions/{v}             GET (요약)
/analyses/{anid}/versions/{v}/ir          GET (IR, 부분 조회 지원)
/analyses/{anid}/versions/{v}/edits       POST (JSON Patch → 새 버전)
/analyses/{anid}/versions/{v}/stems/{stem} GET (presigned URL, 검토용 재생)
/instruments                              GET
/instruments/{id}                         GET
/ensembles                                GET, POST
/ensembles/{eid}                          GET, PUT, DELETE
/ensembles/presets                        GET
/projects/{pid}/arrangements              POST, GET
/arrangements/{arid}                      GET, PATCH(name), DELETE
/arrangements/{arid}/versions             GET
/arrangements/{arid}/versions/{v}         GET
/arrangements/{arid}/versions/{v}/ir      GET
/arrangements/{arid}/versions/{v}/musicxml GET (뷰어용, 파트 선택)
/arrangements/{arid}/versions/{v}/edits   POST (사용자 수정 → 재검증 → 새 버전)
/arrangements/{arid}/versions/{v}/regenerate POST (마디 범위 재생성)
/arrangements/{arid}/versions/{v}/validation GET
/arrangements/{arid}/versions/{v}/exports POST, GET
/exports/{xid}                            GET (presigned download URL)
/jobs/{jid}                               GET
/jobs/{jid}/events                        GET (SSE)
/jobs/{jid}/cancel                        POST
/key-suggestions                          POST (편성 기준 키 추천)
```

## 3. 엔드포인트 상세

### 3.1 업로드

**POST `/projects/{pid}/assets`** — 업로드 세션 생성

```json
// request
{ "filename": "song.flac", "mime_type": "audio/flac", "size_bytes": 31457280,
  "kind": "audio", "rights_attested": true }
// 201 response
{ "asset": { "id": "…", "status": "pending_upload", "kind": "audio" },
  "upload": { "method": "PUT", "url": "https://storage…(presigned)", "headers": {"Content-Type":"audio/flac"},
              "expires_at": "2026-12-04T10:15:00Z",
              "multipart": null } }
```
- 사전 검증: 확장자/MIME 허용 목록(mp3, wav, flac, mid, midi, musicxml, mxl), 크기 ≤ 플랜 한도, `rights_attested=true` 필수.
- 50MB 이상(플랜 허용 시) → multipart(parts 배열 URL) 또는 TUS 엔드포인트.
- 클라이언트는 XHR `upload.onprogress`로 진행률 표시.

**POST `/assets/{aid}/complete`** → `202 { "job": {...type:"validate"} }` — 서버가 매직 바이트, ffprobe, 길이, sha256 계산. 결과 `asset.status = ready | rejected(reject_reason)`.

### 3.2 분석

> **Phase 2 구현 현황 (실제 동작하는 엔드포인트).** 아래 "목표 설계"의 분석 버전/교정(edits) API는 Phase 4(교정 루프)에서 구현한다. Phase 2에서는 프로젝트 단위 분석 작업만 제공한다.
>
> | 메서드 | 경로 | 설명 |
> |---|---|---|
> | POST | `/api/v1/projects/{id}/analyses` | 현재 원본 오디오에 대한 분석 작업 생성 → `202` + Job(`type="analysis"`, `execution_mode="production"`, 단계: preprocess·separate·transcribe·rhythm·harmony·structure·build_ir) |
> | GET | `/api/v1/projects/{id}/analyses` | 분석 작업 목록(최신순) |
> | GET | `/api/v1/projects/{id}/analysis` | 현재 원본에 대한 최신 **성공** 분석(Job + `result` 요약 + 산출물 목록). 없으면 `404 NO_ANALYSIS` |
>
> 요청 본문(모두 선택, 알 수 없는 필드는 422): `{"separate": true, "compare_models": false, "input_class_hint": null}`
> — `input_class_hint`: `vocal_with_accomp | instrumental_with_accomp | small_ensemble | solo_piano`(자동 분류 대신 사용자 지정).
>
> 오류: `503 ANALYSIS_DISABLED`(서버 `ANALYSIS_PROFILE=disabled`), `409 NO_SOURCE`, `422 UNSUPPORTED_INPUT`(MIDI/MusicXML은 분석 불필요), `409 JOB_ACTIVE`, `503 QUEUE_UNAVAILABLE`.
> 작업 실패 시 Job의 `error_code`: `DURATION_TOO_SHORT`, `SILENT_AUDIO`, `CORRUPT_FILE`, `NO_AUDIO_STREAM`, `TRANSCRIPTION_FAILED`(모든 채보 모델 실패), `MODEL_LOAD_FAILED`, `FFMPEG_MISSING`, `ML_UNAVAILABLE`, `SOURCE_MISSING`, `ANALYSIS_ERROR`(내부 오류). 선택 단계 실패(예: 분리 실패)는 작업을 실패시키지 않고 `result.errors[]`와 IR `provenance.adapters[].degraded`에 기록된다.
>
> 산출물(`artifacts[].kind`): `ir`(analysis.ir.json, Musical IR v1), `analysis_json`(analysis-summary.json), `stem`(stem-{vocals,drums,bass,other}.flac), `transcription_midi`(모델별 채보 MIDI). 다운로드는 기존 `GET /artifacts/{id}/download`.
> `result`(요약)는 BPM·키·박자·코드·구간·리듬 기술자 각각의 `confidence`와 대안 후보, 모델별 채보 통계, 모델 간 일치도 행렬, 단계별 소요시간, `confidence_calibrated: false`를 포함한다.

#### 목표 설계 (Phase 4 이후)


**POST `/assets/{aid}/analyses`**

```json
// request
{ "options": {
    "input_class": "auto",              // auto | solo_piano | monophonic | vocal_with_accomp | small_ensemble | large_ensemble
    "separation_quality": "standard",   // standard(htdemucs) | high(htdemucs_ft)
    "time_range": null                  // [start_s, end_s] 부분 분석 (선택)
} }
// 202
{ "analysis": { "id": "…", "status": "queued", "execution_mode": "production", "pipeline_version": "0.1.0" },
  "job": { "id": "…", "status": "queued", "progress": 0 } }
```
- `409 CONFLICT` if asset not `ready`. `402 QUOTA_EXCEEDED`.
- 개발 환경에서 mock 프로필이면 `execution_mode: "mock"`이 응답에 명시.

**GET `/analyses/{anid}/versions/{v}`**

```json
{ "id": "…", "version": 2, "created_by": "user_edit", "execution_mode": "production",
  "summary": { "duration_s": 212.4, "bpm": 92.1, "tempo_variable": false,
               "time_signature": "4/4", "key": "Eb major", "key_confidence": 0.74,
               "input_class": "vocal_with_accomp", "n_sections": 7, "n_chords": 64,
               "melody_notes": 412, "mean_confidence": 0.71, "low_confidence_ratio": 0.18,
               "recommended_modes": ["rearrangement", "preservation_skeleton"],
               "warnings": ["MULTI_INSTRUMENT_MIX: full-note transcription is approximate"] },
  "adapters": [ { "step": "separate", "name": "demucs.htdemucs", "version": "4.0.1", "execution_mode": "production", "degraded": false } ] }
```

**GET `/analyses/{anid}/versions/{v}/ir?measures=1-16&parts=melody,bass&fields=notes,chords`** → IR 부분(JSON, MUSICAL_IR_SCHEMA). 전체는 `Accept: application/zstd` 시 압축 원본.

**POST `/analyses/{anid}/versions/{v}/edits`**

```json
{ "base_sha256": "…",            // 낙관적 동시성
  "patch": [ { "op": "replace", "path": "/global/key_map/0/tonic", "value": "C" },
             { "op": "replace", "path": "/global/key_map/0/mode", "value": "minor" } ],
  "recompute": ["quantize"] }   // 다운스트림 재계산 범위
// 201 → 새 버전 { "version": 3, "job": {...} | null }
```
- 허용 경로 화이트리스트(전역 맵, 코드, 섹션, 멜로디/베이스 레이어 음표). 서버가 IR 불변식 재검증 → 실패 시 422.

### 3.3 악기 / 편성

**GET `/instruments`** → `[{ "id": "violin", "version": 1, "names": {...}, "family": "strings_bowed", "range": {...}, "difficulty_levels": [...], "techniques": [...] }]`

**POST `/ensembles`**

```json
{ "project_id": "…", "name": "String Quartet + Flute",
  "members": [
    { "instrument_id": "violin", "label": "Violin I",  "players": 1, "difficulty": "intermediate", "fixed_role": "melody" },
    { "instrument_id": "violin", "label": "Violin II", "players": 1, "difficulty": "intermediate" },
    { "instrument_id": "viola",  "players": 1, "difficulty": "beginner",
      "overrides": { "range": { "max": 74 }, "techniques_forbidden": ["tremolo"] } },
    { "instrument_id": "cello",  "players": 2, "difficulty": "intermediate" },
    { "instrument_id": "flute",  "players": 1, "difficulty": "advanced" }
  ] }
```
- 서버는 overrides를 프로파일 범위 내로 검증(확장 요청은 422 또는 경고 플래그 `override_outside_profile`).
- 응답에 해석 완료된 `effective_profile` 포함.

**POST `/key-suggestions`** `{ "analysis_version_id", "ensemble_id" }` → `[{ "key": "D major", "semitones": -1, "score": 0.91, "reasons": ["violin open strings", "cello range fit 98%"] }]`

### 3.4 편곡

**POST `/projects/{pid}/arrangements`**

```json
{ "name": "Quartet v1",
  "analysis_version_id": "…",
  "ensemble_id": "…",
  "mode": "rearrangement",               // preservation | preservation_skeleton | rearrangement
  "settings": {
    "style": "classical_chamber",         // classical_chamber | romantic | baroque | pop_ballad | film | minimal | jazz_light
    "difficulty": "intermediate",         // 전체 기본값(멤버별 값 우선)
    "fidelity": 70,                       // 0..100 (preservation 모드에서는 무시/100)
    "key": { "preserve": false, "target": "D major" },
    "tempo": { "preserve": true, "target_bpm": null },
    "constraints": [
      { "type": "role_lock", "part": "Violin I", "role": "melody", "measures": null },
      { "type": "rest", "part": "Flute", "measures": [1, 8] },
      { "type": "technique_forbid", "part": "Cello", "technique": "pizzicato" }
    ],
    "seed": 42                            // D-006: LLM/자연어 제약 없음
  } }
// 202
{ "arrangement": { "id": "…" }, "job": { "id": "…", "status": "queued" } }
```

#### Phase 3 구현 (현재 동작)

- `POST /projects/{pid}/arrangements` · `PUT /arrangements/{arid}` — 본문 `{ "name", "settings" }`. `settings`는 위 형식에 더해
  `plan_override`(선택): 결과 리포트의 `arrangement.plan`(ArrangementPlan JSON)을 사용자가 수정한 것. 저장 시 스키마 검증, 실패하면 `422`.
  실행 시 현재 편성·구간과 맞지 않거나 구간마다 멜로디 담당이 정확히 1개가 아니면 무시하고 규칙 전략으로 대체하며 그 사유를 결과에 기록(`plan_override_ignored`).
  설정 화면에서 해제할 수 있다(`plan_override: null`).
- `POST /arrangements/{arid}/run` → `202` 작업. 프로젝트 원본 자산의 **가장 최근 성공한 분석 작업의 IR**을 입력으로 실제 편곡 엔진(`pipeline_name="arrangement-pipeline"`, `execution_mode="production"`)을 실행.
  분석 결과가 없으면: 개발 환경 + `PIPELINE_PROFILE=mock`이면 MOCK 파이프라인(`execution_mode="mock"`, 모든 산출물에 MOCK 표시), 그 외에는 `409 NO_ANALYSIS`.
  운영 환경에서 MOCK 설정이면 `409 MOCK_NOT_ALLOWED`. 기타: `409 NO_SOURCE`, `409 NO_ENSEMBLE`, `409 JOB_ACTIVE`, `422 INVALID_CONSTRAINT`.
- 산출물(`artifacts[].kind`): `musicxml`(arrangement.musicxml), `midi`(arrangement.mid), `ir`(arrangement.ir.json, stage=arranged),
  `analysis_json`(arrangement-report.json: 결과 요약 + `changes`(원곡 음표별 처리 이력) + `notes_view`(비교 피아노 롤 데이터)).
- 작업 `result`(요약): `notice`, `analysis`(bpm·박자·조·구간·입력 품질), `arrangement`(mode, style, `plan_source`, `plan_variant`, `rationale`, `plan`, `parts[].roles_by_section`),
  `objective`(값·항목·가중치·후보), `fidelity`, `compliance`, `validation`, `changes_summary`, `quality_verified_by_listening: false`.

> 아래 버전 관리·부분 재생성·음표 편집 엔드포인트는 목표 설계(Phase 8)이며 아직 구현되지 않았다.

**GET `/arrangements/{arid}/versions/{v}`**

```json
{ "version": 1, "status": "valid_with_warnings", "engine_version": "0.1.0",
  "plan_source": "rules", "mode": "rearrangement",
  "fidelity_metrics": { "melody_pitch_preservation": 0.94, "harmony_preservation": 0.81, "rhythm_similarity": 0.62 },
  "validation": { "errors": 0, "warnings": 5, "info": 12, "auto_fix_rounds": 1 },
  "parts": [ { "id": "vln1", "label": "Violin I", "instrument_id": "violin" }, … ],
  "exports_available": ["musicxml","midi","pdf_score","pdf_parts","mp3"] }
```

**POST `/arrangements/{arid}/versions/{v}/regenerate`** `{ "measures": [17, 32], "parts": ["Viola"], "seed": 7, "instructions": "더 단순하게" }` → 202 job → 새 버전.

**POST `/arrangements/{arid}/versions/{v}/edits`** — 사용자의 음표 수정(뷰어 편집) JSON Patch → 재검증 → 새 버전(`created_by=user_edit`). ERROR가 생기면 저장은 되지만 `status=invalid` 및 내보내기 시 경고.

**GET `/arrangements/{arid}/versions/{v}/validation`**

```json
{ "validator_version": "0.1.0",
  "issues": [
    { "rule_id": "RANGE_COMFORT", "severity": "warning", "part_id": "vla", "measure_index": 23,
      "note_ids": ["n_8812"], "message": "Viola: B5 is above the comfortable range for beginner (≤ A4).",
      "auto_fixed": false, "suggestion": "Move down an octave" } ] }
```

### 3.5 내보내기

**POST `/arrangements/{arid}/versions/{v}/exports`** `{ "formats": ["pdf_score","pdf_parts","musicxml","midi","mp3"], "options": { "score_transposed": false, "page_size": "A4" } }` → 202 job. 완료 후 **GET `/exports/{xid}`** → `{ "url": "presigned…", "expires_at": "…" }`. 여러 형식은 `zip`으로 묶음 옵션.

### 3.6 작업 상태

**GET `/jobs/{jid}`**

```json
{ "id": "…", "type": "analysis", "status": "running", "progress": 46.5,
  "steps": [ { "step": "separate", "status": "succeeded", "adapter": "demucs.htdemucs", "execution_mode": "production", "duration_ms": 18234 },
             { "step": "beats", "status": "running" } ],
  "eta_s": 41, "error": null }
```

**GET `/jobs/{jid}/events`** (SSE, `text/event-stream`)
```
event: step
data: {"step":"notes","status":"running","progress":61.0}

event: done
data: {"status":"succeeded","result":{"analysis_version_id":"…"}}
```
SSE 미지원 환경은 폴링(2~5초 지수 증가).

## 4. 보안 요구사항(API 레벨)

- 모든 리소스 조회는 owner 검사, 타인 리소스는 404.
- presigned URL TTL: 업로드 15분, 다운로드 10분. URL은 로그에 남기지 않음.
- JSON Patch 경로 화이트리스트, 최대 패치 크기(1 MB / 5,000 ops).
- CORS: 웹 오리진만 허용. CSRF: Bearer 토큰 사용(쿠키 세션 미사용)으로 회피, BFF 사용 시 SameSite=strict 쿠키 + CSRF 토큰.
- 업로드 파일명은 저장 키에 사용하지 않음(UUID 키).

## 5. 버전 관리

- URL 메이저 버전(`/api/v1`). 하위호환 깨지는 변경은 v2.
- 응답에 `X-API-Version`, `X-Engine-Versions` 헤더(파이프라인/편곡/검증기 버전).
