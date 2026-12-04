# DATABASE SCHEMA

> 상태: Phase 0 초안 v0.1 · 2026-12-04 · PostgreSQL 16 (Supabase 호환) · 마이그레이션: Alembic(SQLAlchemy 2.0)

---

## 1. 원칙

- **대용량 데이터는 DB에 넣지 않는다**: 음원·스템·IR·내보내기 파일은 오브젝트 스토리지, DB에는 경로·해시·메타데이터만.
- PK는 `uuid`(v7 권장, 시간 정렬), 외부 노출 ID도 동일.
- 모든 사용자 소유 테이블에 `owner_id` + RLS 정책. API는 service role이 아닌 사용자 컨텍스트로 접근하거나, API에서 owner 검사를 강제(이중 방어).
- 불변 스냅샷(분석 결과/편곡 버전)은 UPDATE 금지 — 새 행 INSERT.
- 상태 머신 컬럼은 `text` + CHECK 제약(enum 타입은 마이그레이션 비용이 높음).
- 소프트 삭제 대신 **실제 삭제**(개인정보·저작권 요청 대응), 감사 로그는 별도 보존.

## 2. ERD (요약)

```
auth.users (Supabase)
   │1
   ▼1
profiles ──1:N── projects ──1:N── audio_assets / symbolic_assets (= source_assets)
                    │                  │1
                    │                  ▼N
                    │              analysis_runs ──1:N── job_steps
                    │                  │1               (jobs 공통)
                    │                  ▼N
                    │              analysis_versions (IR 스냅샷, 사용자 교정 시 증가)
                    │                  │1
                    ├──1:N── ensembles ──1:N── ensemble_members ──N:1── instrument_definitions
                    │                  │
                    │                  ▼
                    └──1:N── arrangements (analysis_version × ensemble × settings)
                                       │1
                                       ▼N
                                 arrangement_versions ──1:1── validation_reports ──1:N── validation_issues
                                       │1
                                       ▼N
                                    exports

model_registry, usage_events, quotas, audit_logs, ir_edits
```

## 3. DDL

```sql
-- 확장
create extension if not exists pgcrypto;

-- 공통: updated_at 트리거 함수
create or replace function set_updated_at() returns trigger language plpgsql as $$
begin new.updated_at = now(); return new; end $$;

-------------------------------------------------------------------------------
-- 3.1 사용자
-------------------------------------------------------------------------------
create table profiles (
  id            uuid primary key references auth.users(id) on delete cascade,
  display_name  text,
  locale        text not null default 'ko' check (locale in ('ko','en')),
  plan          text not null default 'free' check (plan in ('free','pro','edu','admin')),
  consent_training boolean not null default false,   -- 교정 데이터 모델 개선 활용 동의
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);

-------------------------------------------------------------------------------
-- 3.2 프로젝트 / 입력 자산
-------------------------------------------------------------------------------
create table projects (
  id          uuid primary key default gen_random_uuid(),
  owner_id    uuid not null references profiles(id) on delete cascade,
  title       text not null check (char_length(title) between 1 and 200),
  description text,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
create index on projects(owner_id, created_at desc);

create table source_assets (
  id              uuid primary key default gen_random_uuid(),
  project_id      uuid not null references projects(id) on delete cascade,
  owner_id        uuid not null references profiles(id) on delete cascade,
  kind            text not null check (kind in ('audio','midi','musicxml')),
  original_filename text not null,
  mime_type       text not null,
  size_bytes      bigint not null check (size_bytes > 0),
  sha256          char(64),
  storage_key     text not null unique,         -- raw/{project}/{asset}.{ext}
  status          text not null default 'pending_upload'
                  check (status in ('pending_upload','uploaded','validating','ready','rejected','deleted')),
  reject_reason   text,
  -- 오디오 메타 (ffprobe)
  duration_s      numeric(8,3),
  sample_rate     int,
  channels        smallint,
  codec           text,
  rights_attested boolean not null,              -- 업로드 시 권리 확인 체크
  retention_until timestamptz,                   -- 원본 자동 삭제 시점
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
create index on source_assets(project_id);
create index on source_assets(owner_id, sha256);

-------------------------------------------------------------------------------
-- 3.3 작업(Job) 공통
-------------------------------------------------------------------------------
create table jobs (
  id            uuid primary key default gen_random_uuid(),
  owner_id      uuid not null references profiles(id) on delete cascade,
  project_id    uuid references projects(id) on delete cascade,
  type          text not null check (type in ('analysis','arrangement','render','export','reanalyze_partial')),
  status        text not null default 'queued'
                check (status in ('queued','running','succeeded','failed','cancelled')),
  progress      numeric(5,2) not null default 0 check (progress between 0 and 100),
  celery_task_id text,
  input_hash    text,                     -- 멱등/캐시 키
  error_code    text,
  error_message text,                     -- 사용자 노출용(내부 스택트레이스 금지)
  attempts      smallint not null default 0,
  queued_at     timestamptz not null default now(),
  started_at    timestamptz,
  finished_at   timestamptz
);
create index on jobs(owner_id, queued_at desc);
create index on jobs(status) where status in ('queued','running');

create table job_steps (
  id          bigserial primary key,
  job_id      uuid not null references jobs(id) on delete cascade,
  step        text not null,              -- 'preprocess','separate','beats','key','chord','notes','fuse','quantize',...
  status      text not null check (status in ('pending','running','succeeded','failed','skipped','cached')),
  adapter     text,                       -- 'demucs.htdemucs'
  adapter_version text,
  execution_mode text check (execution_mode in ('production','mock','fallback')),
  degraded    boolean not null default false,
  metrics     jsonb not null default '{}',  -- duration_ms, gpu_mem_mb, rtf, mean_confidence
  started_at  timestamptz,
  finished_at timestamptz,
  unique (job_id, step)
);

-------------------------------------------------------------------------------
-- 3.4 분석
-------------------------------------------------------------------------------
create table analysis_runs (
  id               uuid primary key default gen_random_uuid(),
  source_asset_id  uuid not null references source_assets(id) on delete cascade,
  owner_id         uuid not null references profiles(id) on delete cascade,
  job_id           uuid references jobs(id) on delete set null,
  pipeline_version text not null,
  profile          text not null,            -- 'production' | 'dev-mock' | 'cpu-only'
  execution_mode   text not null check (execution_mode in ('production','mock','mixed')),
  input_class      text,
  input_class_confidence numeric(4,3),
  options          jsonb not null default '{}',   -- separation model, hq flag, user-forced input_class
  status           text not null default 'queued'
                   check (status in ('queued','running','succeeded','failed')),
  created_at       timestamptz not null default now()
);

create table analysis_versions (
  id               uuid primary key default gen_random_uuid(),
  analysis_run_id  uuid not null references analysis_runs(id) on delete cascade,
  owner_id         uuid not null references profiles(id) on delete cascade,
  version          int not null check (version >= 1),
  parent_version_id uuid references analysis_versions(id),
  created_by       text not null check (created_by in ('pipeline','user_edit','partial_reanalysis')),
  ir_storage_key   text not null,
  ir_sha256        char(64) not null,
  ir_schema_version text not null,
  summary          jsonb not null,           -- {bpm, key, time_sig, duration_s, n_notes, n_sections, mean_conf, low_conf_ratio}
  execution_mode   text not null check (execution_mode in ('production','mock','mixed')),
  created_at       timestamptz not null default now(),
  unique (analysis_run_id, version)
);

create table ir_edits (                      -- 사용자 교정 이력 (JSON Patch)
  id               bigserial primary key,
  from_version_id  uuid not null references analysis_versions(id) on delete cascade,
  to_version_id    uuid not null references analysis_versions(id) on delete cascade,
  owner_id         uuid not null references profiles(id) on delete cascade,
  patch            jsonb not null,           -- RFC 6902
  edit_kinds       text[] not null,          -- {'tempo','downbeat','key','chord','melody_note'}
  created_at       timestamptz not null default now()
);

-------------------------------------------------------------------------------
-- 3.5 악기 / 편성
-------------------------------------------------------------------------------
create table instrument_definitions (
  id          text not null,                -- 'violin'
  version     int  not null,
  owner_id    uuid references profiles(id) on delete cascade,   -- null = 시스템 기본
  is_active   boolean not null default true,
  family      text not null,
  profile     jsonb not null,               -- INSTRUMENT_DATABASE §3 스키마 전체 (JSON Schema 검증 후 저장)
  profile_sha256 char(64) not null,
  created_at  timestamptz not null default now(),
  primary key (id, version)
);

create table ensembles (
  id          uuid primary key default gen_random_uuid(),
  project_id  uuid references projects(id) on delete cascade,     -- null = 사용자 프리셋
  owner_id    uuid not null references profiles(id) on delete cascade,
  name        text not null,
  is_preset   boolean not null default false,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);

create table ensemble_members (
  id                 uuid primary key default gen_random_uuid(),
  ensemble_id        uuid not null references ensembles(id) on delete cascade,
  position           smallint not null,          -- 총보 순서
  instrument_id      text not null,
  instrument_version int  not null,
  label              text,                       -- 'Violin I'
  players            smallint not null default 1 check (players between 1 and 32),
  difficulty         text not null check (difficulty in ('beginner','intermediate','advanced','professional')),
  overrides          jsonb not null default '{}',  -- {range:{min,max}, comfortable:{...}, max_simultaneous, techniques_allowed[], techniques_forbidden[]}
  fixed_role         text,                       -- 'melody' 등 (제약)
  foreign key (instrument_id, instrument_version) references instrument_definitions(id, version),
  unique (ensemble_id, position)
);

-------------------------------------------------------------------------------
-- 3.6 편곡
-------------------------------------------------------------------------------
create table arrangements (
  id                   uuid primary key default gen_random_uuid(),
  project_id           uuid not null references projects(id) on delete cascade,
  owner_id             uuid not null references profiles(id) on delete cascade,
  analysis_version_id  uuid not null references analysis_versions(id),
  ensemble_id          uuid not null references ensembles(id),
  name                 text not null,
  mode                 text not null check (mode in ('preservation','preservation_skeleton','rearrangement')),
  settings             jsonb not null,    -- style, difficulty, fidelity(0-100), key_preserve, target_key, tempo_preserve, target_bpm, constraints[], natural_language_constraints, seed
  created_at           timestamptz not null default now()
);

create table arrangement_versions (
  id                 uuid primary key default gen_random_uuid(),
  arrangement_id     uuid not null references arrangements(id) on delete cascade,
  owner_id           uuid not null references profiles(id) on delete cascade,
  version            int not null,
  parent_version_id  uuid references arrangement_versions(id),
  created_by         text not null check (created_by in ('engine','user_edit','partial_regen','auto_fix')),
  job_id             uuid references jobs(id) on delete set null,
  engine_version     text not null,
  plan_source        text not null check (plan_source in ('rules','llm','llm+rules')),
  plan               jsonb not null,           -- ArrangementPlan
  llm_usage          jsonb,                    -- {model, input_tokens, output_tokens, cost_usd_est, request_id}
  ensemble_snapshot  jsonb not null,           -- 해석 완료 프로파일 사본
  ir_storage_key     text not null,
  ir_sha256          char(64) not null,
  fidelity_metrics   jsonb not null default '{}',
  status             text not null check (status in ('valid','valid_with_warnings','invalid')),
  created_at         timestamptz not null default now(),
  unique (arrangement_id, version)
);

create table validation_reports (
  id                     uuid primary key default gen_random_uuid(),
  arrangement_version_id uuid not null unique references arrangement_versions(id) on delete cascade,
  validator_version      text not null,
  n_errors   int not null, n_warnings int not null, n_info int not null,
  auto_fix_rounds smallint not null default 0,
  created_at timestamptz not null default now()
);

create table validation_issues (
  id            bigserial primary key,
  report_id     uuid not null references validation_reports(id) on delete cascade,
  rule_id       text not null,             -- 'RANGE_ABSOLUTE'
  severity      text not null check (severity in ('error','warning','info')),
  part_id       text,
  measure_index int,
  note_ids      text[],
  message_key   text not null,             -- i18n 키
  params        jsonb not null default '{}',
  auto_fixed    boolean not null default false,
  fix_description text
);
create index on validation_issues(report_id, severity);

create table exports (
  id                     uuid primary key default gen_random_uuid(),
  arrangement_version_id uuid not null references arrangement_versions(id) on delete cascade,
  owner_id               uuid not null references profiles(id) on delete cascade,
  format       text not null check (format in ('musicxml','mxl','midi','pdf_score','pdf_parts','pdf_part','wav','mp3','zip')),
  part_id      text,                       -- 파트별 출력
  storage_key  text not null,
  size_bytes   bigint,
  sha256       char(64),
  renderer     text,                       -- 'verovio 4.x', 'fluidsynth 2.x + MuseScore_General'
  status       text not null check (status in ('pending','ready','failed')),
  created_at   timestamptz not null default now()
);

-------------------------------------------------------------------------------
-- 3.7 운영
-------------------------------------------------------------------------------
create table model_registry (
  name           text not null,           -- 'demucs.htdemucs_ft'
  version        text not null,
  weights_sha256 char(64),
  code_license   text not null,
  weights_license text,
  training_data_notes text,
  legal_status   text not null check (legal_status in ('approved','pending_review','rejected','research_only')),
  enabled_in     text[] not null default '{}',   -- {'dev','staging','production'}
  primary key (name, version)
);

create table usage_events (
  id         bigserial primary key,
  owner_id   uuid not null references profiles(id) on delete cascade,
  kind       text not null check (kind in ('analysis_seconds','arrangement','export','llm_tokens')),
  amount     numeric not null,
  ref_id     uuid,
  created_at timestamptz not null default now()
);
create index on usage_events(owner_id, created_at);

create table quotas (
  plan                  text primary key,
  monthly_analysis_seconds int not null,
  monthly_arrangements  int not null,
  max_file_mb           int not null,
  max_duration_s        int not null,
  llm_enabled           boolean not null
);

create table audit_logs (
  id         bigserial primary key,
  actor_id   uuid,
  action     text not null,              -- 'asset.delete', 'project.delete', 'admin.model.enable'
  target     text,
  meta       jsonb not null default '{}',
  ip_hash    text,
  created_at timestamptz not null default now()
);
```

## 4. RLS 정책 (예시)

```sql
alter table projects enable row level security;
create policy projects_owner on projects
  using (owner_id = auth.uid()) with check (owner_id = auth.uid());
-- source_assets, analysis_runs, analysis_versions, ensembles, arrangements, arrangement_versions,
-- exports, jobs, ir_edits, usage_events 모두 동일 패턴.
-- instrument_definitions: select는 (owner_id is null or owner_id = auth.uid()), insert/update는 owner_id = auth.uid().
-- model_registry, quotas, audit_logs: 일반 사용자 접근 불가(service role only).
```
워커는 service role로 접근하므로 RLS를 우회한다 → 워커 코드에서 owner 일관성 검사 필수(태스크 입력에 owner_id 포함, 대상 행 owner와 대조).

## 5. 스토리지 버킷 정책

| 버킷 | 접근 | 수명주기 |
|---|---|---|
| `raw` | presigned PUT(업로드)/GET(본인), 공개 불가 | `retention_until` 후 삭제 배치 |
| `work` | 워커 전용 | 스템 7일, raw 모델 출력 30일 |
| `ir` | API 경유 | 프로젝트 삭제 시 |
| `exports` | presigned GET(10분 TTL) | 프로젝트 삭제 시 |

## 6. 삭제 처리

`project` 삭제 → DB cascade → `storage_gc` 태스크가 해당 prefix 전체 삭제 → `audit_logs` 기록. 사용자 계정 삭제는 profiles cascade + 스토리지 prefix 전체 삭제, 72시간 SLA.

## 7. 마이그레이션 정책

- Alembic revision은 PR 단위, 다운그레이드 스크립트 필수(데이터 손실 마이그레이션은 2단계: 확장 → 백필 → 축소).
- CI에서 빈 DB에 `upgrade head` → `downgrade base` → `upgrade head` 검사.
