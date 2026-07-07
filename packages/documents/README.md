# jobfitengine-documents

Status: Implemented (M23).

Resume parsing and structured candidate-profile extraction: turn an
uploaded PDF/DOCX resume into plain text, then into a validated
`ProfileData` record via one LLM completion call. Cover letter generation,
resume drafting, and ATS audits are future work under this same package
(see `docs/future-plans.md`).

## Public API

- `parse_resume(content_type, data) -> str` — layout-blind text extraction
  for `application/pdf` and
  `application/vnd.openxmlformats-officedocument.wordprocessingml.document`.
  Raises `ResumeParseError` with a stable `reason` code
  (`corrupt_file`, `encrypted_pdf`, `no_extractable_text`) or plain
  `ValueError` for an unsupported content type. `supported_content_types()`
  lists the accepted MIME types.
- `ProfileData` (+ `ContactInfo`, `WorkExperience`, `EducationEntry`,
  `Certification`, `LanguageSkill`) — the extraction output schema, the
  shape of `profile_versions.data`, and the PATCH body of the profile API,
  all in one Pydantic contract. Every field is optional and unknown keys
  are ignored: extraction must never fabricate, so anything the resume
  does not state stays absent rather than guessed.
- `ProfileExtractionPipeline(completion_client, completion_model,
  timeout_seconds=None).run(resume_text) -> ProfileExtractionResult` — one
  completion call, prompt `documents/profile_extraction` (see
  `packages/ai`), parses and validates the JSON reply against
  `ProfileData`.

## Design decisions

- **Layout-blind parsing, no OCR.** `pypdf`/`python-docx` extract text only;
  no attempt is made to reconstruct columns, tables as tables, or headers —
  the downstream LLM call recovers structure from the raw text. Scanned or
  image-only PDFs have no extractable text and are rejected with
  `no_extractable_text` rather than run through OCR (deferred; see
  `docs/future-plans.md`).
- **Stable reason codes.** Parse failures raise `ResumeParseError` with one
  of three reason strings, stored on the `resumes` row and shown to the
  user as-is — no free-text parser errors leak into the UI.
- **Extraction failure policy** mirrors `EnhancementPipeline`: a permanent
  problem (4xx from the gateway, blank/non-JSON reply, schema-invalid
  payload, a prompt that fails to compose) is swallowed into a failed
  `ProfileExtractionResult` and the caller (the Celery task in
  `apps/api/app/workers/documents_tasks.py`) marks the profile
  `extraction_failed` with no retry — retrying cannot fix a permanent
  problem. A transient gateway failure (timeout/5xx/429) re-raises so the
  Celery caller can autoretry with backoff.

## Dependencies

- `pypdf` and `python-docx` — both pure-Python (no native/system
  dependencies to install or patch for security advisories) and small
  enough to audit; sufficient for text extraction, which is all this
  package needs from either format.
- `jobfitengine-shared`, `jobfitengine-ai`, `jobfitengine-llm-gateway` —
  logging, versioned prompts, and the completion client abstraction.

## Security

- Resume text is sensitive personal data. It is never logged — not the raw
  file, not the parsed text, not the LLM prompt or its raw response.
  Logging in this package carries ids, statuses, and error-type names only.
- Resume text is also untrusted LLM input (prompt injection is a bounded,
  accepted risk): the pipeline never executes or forwards instructions
  found in resume text, and any extraction result that fails to validate
  against `ProfileData` is discarded as a failure, never partially trusted.
- **Data egress:** profile extraction sends the parsed resume text to the
  configured LLM gateway. The default chat model `free-llm-pool` routes
  through LiteLLM to **external providers** (OpenRouter/Gemini) — the same
  disclosure that applies to `packages/enhancement`. Set
  `DEFAULT_CHAT_MODEL=ollama/qwen3:4b` (or another local model) to keep
  resume content on infrastructure you control.

## Boundaries

SQLAlchemy-free. Persistence (`resumes`, `user_profiles`, `profile_versions`,
`profile_sources`), the upload/profile HTTP API, and the `extract_profile`
Celery task live in `apps/api` (`app/models/documents.py`,
`app/services/documents/`, `app/routers/resumes.py`,
`app/routers/profiles.py`, `app/workers/documents_tasks.py`).

## Developer workflow

```bash
cd packages/documents
pytest tests
ruff check . && mypy src && pylint src/jobfitengine_documents tests
```

Or via Docker from the repo root: `make test-documents` / `make lint-documents`.

Logging component: `documents` (env: `LOG_DOCUMENTS_LEVEL`); domain is
`general` (a resume/profile is not portal-scoped).
