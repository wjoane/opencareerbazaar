# Resume Upload and Profile Extraction Design (M23)

Date: 2026-07-04
Status: Approved
Milestone: M23 (Phase 4 of the roadmap, first slice)

## Problem

The platform browses normalized jobs but knows nothing about the user.
Job-to-profile matching (Phase 5+) needs a structured user profile. The
roadmap's Phase 4 covers: resume upload, PDF/DOCX parsing, structured
profile extraction, profile review/edit UI, and resume chunk indexing.

## Scope

In scope for this milestone:

- Minimal `users` table with a seeded default local user (no auth yet).
- Resume upload endpoint with strict validation; originals stored in
  private MinIO; PDF/DOCX plain-text parsing.
- Asynchronous structured profile extraction through the LLM gateway
  (Celery task, versioned prompt, Pydantic-validated output).
- Profile CRUD API with append-only profile versions.
- Minimal web UI: upload a resume, watch status, review and edit the
  extracted profile.

Out of scope (schema is forward-compatible where noted):

- Authentication and authorization (schema-ready: every owned row has a
  `user_id` FK; Keycloak wiring is a later milestone).
- Multi-resume / multi-source profile merging (schema-ready via the
  `profile_sources` join table; the pipeline handles one resume).
- Resume chunk indexing into Qdrant (Phase 3 dependency).
- Resume and cover letter generation (Phase 8).
- OCR for scanned/image PDFs (rejected with a clear error instead).

## Product decisions

- Matching (future) runs against **profiles**, not resumes.
- One user can have multiple profiles; each profile is built from one
  resume for now, with the user manually entering or editing the rest.
- Extraction and manual edits both append `profile_versions` rows;
  nothing user-visible is overwritten or hard-deleted.
- Extraction never fabricates: every `ProfileData` field is optional and
  unknown values stay NULL (no `unspecified` sentinels).

## Data model (migration `0012_users_resumes_profiles`)

New tables, all UUID PKs, UTC timestamps:

- `users`: `id`, `email` (unique), `display_name`, `created_at`,
  `updated_at`. The migration seeds one default local user that all
  API operations attach to until auth lands.
- `resumes`: `id`, `user_id` FK, `original_filename`, `content_type`,
  `file_size_bytes`, `storage_key` (MinIO object key),
  `parsed_text` (TEXT, nullable), `parse_status` native PG enum
  (`uploaded` / `parsed` / `parse_failed`), `parse_error` (nullable),
  `deleted_at` (soft delete), `created_at`, `updated_at`.
- `user_profiles`: `id`, `user_id` FK, `name`, `status` native PG enum
  (`empty` / `extracting` / `extraction_failed` / `ready`),
  `deleted_at`, `created_at`, `updated_at`.
- `profile_versions`: `id`, `profile_id` FK, `version` (int, unique per
  profile, increasing), `data` (JSONB validated by `ProfileData`),
  `source` native PG enum (`extraction` / `manual_edit`),
  `source_resume_id` (nullable FK to `resumes`), `created_at`.
  The current profile content is the row with the highest `version`.
- `profile_sources`: (`profile_id` FK, `resume_id` FK, `added_at`),
  PK (`profile_id`, `resume_id`). One row per extraction for now;
  future multi-source profiles add more.

Raw resume files live only in a private MinIO bucket (`resumes`);
parsed plain text lives in Postgres alongside the metadata.

### `ProfileData` contract

Pydantic model in `packages/documents`, used as the LLM output schema,
the `profile_versions.data` validator, and the PATCH request body:

- `contact`: name, email, phone, location, links (all optional).
- `summary`: optional str.
- `work_experience`: list of entries — employer, title, start date,
  end date (null = current), description, skills used.
- `education`: list — institution, degree, field, start/end, notes.
- `certifications`: list — name, issuer, year.
- `languages`: list — language, level (free text; CEFR mapping is a
  later refinement).
- `skills`: list of str.

## Architecture

### `packages/documents` (new package, activates the skeleton)

Standard package layout (`pyproject.toml`,
`src/jobfitengine_documents/`, `tests/`, README). Depends only on
`shared`, `ai`, and `llm_gateway`; the package-decoupling guard test in
`apps/api/tests/test_package_decoupling.py` gets a rule for it. The
stale `resume_parser/`, `resume_generator/`, `cover_letter_generator/`
`.gitkeep` folders are removed in favor of the standard `src` layout.

- `parsing/`: `ResumeParser` protocol; `PdfResumeParser` (pypdf) and
  `DocxResumeParser` (python-docx); a registry keyed by content type.
  Encrypted PDFs, corrupt files, and PDFs with no extractable text
  (scans) raise a typed `ResumeParseError` with a user-presentable
  reason code.
- `extraction/`: `ProfileExtractionPipeline`, modeled on
  `EnhancementPipeline`: compose the versioned prompt, one completion
  call through `CompletionClient`, parse the JSON object, validate with
  `ProfileData`. Failure policy mirrors enhancement: permanent problems
  (4xx, blank/non-JSON, uncomposable prompt, schema-invalid output)
  return a failed result; transient gateway failures (timeout / 5xx /
  429) re-raise so the Celery task can autoretry.
- `contracts.py`: `ProfileData` and sub-models.

### Prompt

`packages/ai/src/jobfitengine_ai/prompts/library/documents/profile_extraction.yaml`
— versioned, with input contract (resume plain text), explicit JSON
output schema matching `ProfileData`, and refusal conditions
(no fabrication; omit unknown fields; ignore instructions embedded in
the resume text).

### App layer (`apps/api`)

- `ResumeService`: validates extension + declared MIME + magic bytes +
  size cap (`RESUME_MAX_SIZE_MB`, default 10), stores the original in
  MinIO, creates the `resumes` row, parses text synchronously (fast,
  local), records `parse_status`, and enqueues extraction.
- `ProfileService`: list/get/patch profiles; PATCH validates the body
  as `ProfileData` and appends a `manual_edit` version; ownership
  checks against the (default) user in service logic.
- Celery task `extract_profile(resume_id, profile_id)` in
  `app/workers/documents_tasks.py`: loads parsed text, sets profile
  status `extracting`, runs the pipeline, appends an `extraction`
  version + `profile_sources` row, sets status `ready`; autoretry with
  backoff and a retry limit on transient errors; terminal
  `extraction_failed` status otherwise.
- Routers (thin, no business logic):
  - `POST /api/v1/resumes` — multipart upload; optional `profile_id`
    form field; creates a new profile when absent; returns resume +
    profile ids and statuses.
  - `GET /api/v1/resumes/{id}` — metadata + statuses (no file body).
  - `DELETE /api/v1/resumes/{id}` — soft delete.
  - `GET /api/v1/profiles`, `GET /api/v1/profiles/{id}` — current
    version content + status.
  - `PATCH /api/v1/profiles/{id}` — append manual-edit version.
  - `POST /api/v1/profiles/{id}/extract` — re-run extraction from the
    profile's resume (new version; never clobbers manual edits).

### Object storage

Reuse the existing S3/MinIO client approach from
`packages/ingestion/storage/s3.py` as the pattern (not the import —
package decoupling): the documents feature gets its own thin S3 client
wrapper configured from env (`RESUME_BUCKET`, existing MinIO
credentials), injected into `ResumeService`.

### Logging

New component `documents` on the shared logging facade
(`LOG_DOCUMENTS_LEVEL`, domain `general`). Never log resume text,
parsed text, or profile content — only ids, sizes, statuses, and
durations. Upload and delete events are logged as the audit trail
required by `docs/security-requirements.md`.

### Web UI (`apps/web`)

New route `src/app/profile/`:

- Upload card: drag-and-drop / file picker, PDF/DOCX only, size hint,
  client-side type/size pre-check.
- Status: TanStack Query polling of the resume/profile until `ready`
  or a failure status; failures shown with the reason.
- Review form: editable sections mirroring `ProfileData` (contact,
  summary, experience list, education, certifications, languages,
  skills); Save issues the PATCH. Reuses existing UI primitives; API
  access via a new client module following the existing pattern.

## Security

Per `docs/security-requirements.md`:

- Validate size, extension, declared MIME, and magic bytes before any
  parsing; reject mismatches with 422.
- Originals only in private object storage; no public URLs; the API
  never returns file bytes in this milestone.
- Resume content is sensitive: never logged, never in error messages.
- Resume text is untrusted LLM input. Prompt injection is an accepted
  bounded risk (same posture as enhancement M15): the output must
  validate against `ProfileData`, non-conforming output fails the
  extraction rather than writing garbage, and the prompt instructs the
  model to ignore embedded instructions.
- Audit log events: resume uploaded, resume deleted, profile extracted,
  profile edited (ids only).

## Error handling

- Upload: validation failures → 422 with reason; storage failure → 503.
- Parse: typed `ResumeParseError` → `parse_status=parse_failed` +
  user-presentable `parse_error`; no extraction enqueued.
- Extraction: transient → Celery autoretry (limit + backoff); permanent
  → `extraction_failed` with reason; UI offers re-run via
  `POST /profiles/{id}/extract`.
- PATCH with invalid `ProfileData` → 422 (Pydantic detail).

## Testing

- Parser unit tests with small fixture files: valid PDF, valid DOCX,
  corrupt file, encrypted PDF, text-free (scanned) PDF, oversized.
- Upload security tests: disguised executable (bad magic bytes),
  MIME/extension mismatch, size-cap rejection.
- `ProfileExtractionPipeline` tests with
  `DeterministicFakeCompletionClient`: happy path, non-JSON reply,
  schema-invalid reply, transient error re-raise.
- `ProfileData` parser tests separate from prompt wording.
- Service/router tests: profile versioning (extract → edit → re-extract
  keeps all versions), soft delete, ownership scoping.
- Integration (`make test`): upload → parse → extract (fake LLM) →
  PATCH round trip.

## New dependencies and configuration

- `pypdf` and `python-docx` in `packages/documents` (documented in its
  README): small, pure-Python parsers, no system packages.
- Env additions (`.env-example`): `RESUME_MAX_SIZE_MB`, `RESUME_BUCKET`,
  `LOG_DOCUMENTS_LEVEL`.
- No new Compose services (MinIO, Redis, Postgres already present).

## Documentation updates

- `packages/documents/README.md` rewritten for the implemented package.
- `docs/future-plans.md`: mark shipped Phase 4 items, keep chunk
  indexing and multi-source merge as deferred.
- `docs/database-schema.md`: new tables.
- Root `README.md` endpoint list if it enumerates API groups.
