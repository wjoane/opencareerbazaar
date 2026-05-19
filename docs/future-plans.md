# Future plans and deferred concepts

This document collects product ideas, planned modules, roadmap steps, and deferred technical options that are not part of the current implemented application.

The current implementation is documented in the root `README.md` and code-local README files. Treat the items below as planning material until there is matching code and tests.

## Product scope ideas

- Job browsing over normalized postings.
- Resume upload and profile extraction.
- User-editable profile preferences and constraints.
- Job-to-profile matching with explanations.
- Application tracking.
- Grounded resume and cover-letter generation.
- User feedback capture for ranking quality.

## Planned application areas

### Job repository and browsing

- Add public job list and job detail APIs.
- Add filters, saved jobs, and match explanations in the web app.
- Add manual URL import.
- Add keyword and semantic search over normalized postings.
- Finish deduplication runtime wiring and expose cluster-backed browsing.
- Add semantic duplicate search after deterministic clustering is stable.

### Resume and profile

- Add resume upload.
- Parse PDF and DOCX files.
- Extract profile data with structured output.
- Add profile review and edit workflows.
- Index resume/profile chunks for retrieval.

### AI, RAG, and labeling

- Implement `packages/ai`.
- Route all model calls through an LLM gateway abstraction.
- Add prompt versioning and parser tests.
- Add retrieval pipelines with source chunk IDs.
- Add LLM labeling workflows for job-profile fit.
- Add evaluator checks for prompt and retrieval quality.

### Matching and model training

- Implement `packages/matching`.
- Generate matching features.
- Store labeled datasets.
- Train a baseline ranking model.
- Track experiments in MLflow.
- Batch score active jobs.
- Return score explanations to the API and web app.

### Application assistant and documents

- Implement `packages/documents`.
- Generate tailored resume draft content grounded in user evidence.
- Generate cover letters grounded in user evidence and job evidence.
- Add unsupported-claim audits.
- Add ATS keyword coverage checks.
- Store generated document metadata.
- Add document export.

### Web application

- Replace the placeholder page with authenticated product screens.
- Add job browsing and filtering.
- Add job detail views.
- Add profile and resume workflows.
- Add application tracking.
- Add document-generation workflows.

### Operations and security

- Add authentication.
- Add backups and restore checks.
- Add rate limiting.
- Add observability dashboards.
- Add upload validation and security tests.
- Add deployment hardening for non-local environments.

## Planned API groups

These endpoint groups are not implemented yet:

```http
GET /api/v1/jobs
GET /api/v1/jobs/{job_id}
POST /api/v1/jobs/import-url
POST /api/v1/jobs/sources/{source_id}/refresh

POST /api/v1/resumes
GET /api/v1/resumes/{resume_id}
POST /api/v1/profiles/extract
GET /api/v1/profiles/{profile_id}
PATCH /api/v1/profiles/{profile_id}

POST /api/v1/matching/label-sample
POST /api/v1/matching/train
POST /api/v1/matching/score
GET /api/v1/matching/profiles/{profile_id}/jobs

POST /api/v1/applications
GET /api/v1/applications
GET /api/v1/applications/{application_id}
PATCH /api/v1/applications/{application_id}
POST /api/v1/applications/{application_id}/generate
GET /api/v1/applications/{application_id}/documents

POST /api/v1/feedback
```

## Planned data areas

Tables and collections still to design or implement:

- users and auth records
- resumes
- user profiles
- job chunks
- profile chunks
- application chunks
- match labels
- match scores
- applications
- generated documents
- feedback events

Qdrant is available in Compose, but these collections are not part of the active product runtime yet.

## Deferred technical options

### Ingestion

- Per-listing Celery scrape task for finer retry control.
- Additional inactive-listing confirmation workflows.
- Additional portal driver variants motivated by concrete portal needs.

### Normalization

- LLM fallback extractor.
- Taxonomy canonicalization for category, skills, team, and department.
- Postgres full-text search fields and indexes.
- Validator-driven fallback behavior.
- DAG or topological ordering for extracted field dependencies.
- Additional extractor strategies such as `markdown_to_text`, `json_decode`, `xpath`, or `jmespath`.
- Moving hard-coded description Markdown assembly into portal YAML once the config surface is stable.

### Deduplication

- Celery task and scheduler/admin entrypoint for `dedup_jobs`.
- Automatic `dedup_jobs` outbox creation after successful normalization.
- Recluster or repair jobs when matching logic changes.
- Fuzzy employer matching beyond normalized company names.
- Semantic duplicate candidate search.
- Optional LLM-assisted decisioning for ambiguous cases.

### Model serving and fine-tuning

- vLLM-backed serving path.
- Fine-tuning dataset export.
- Narrow-task fine-tuning, starting with extraction only if evals justify it.
- Base-model versus fine-tuned model comparison.

## Detailed design references

- [`implementation-steps.md`](implementation-steps.md)
- [`components/`](components/)
- [`superpowers/specs/`](superpowers/specs/)
- [`superpowers/plans/`](superpowers/plans/)
