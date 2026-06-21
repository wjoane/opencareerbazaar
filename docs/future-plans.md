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

- Add saved jobs and match explanations in the web app.
- Add manual URL import.
- Add semantic search over normalized postings (Qdrant dependency).
- Add semantic duplicate search after deterministic clustering is stable.

> Shipped: cluster search and detail APIs (`POST /api/v1/clusters/search`, `GET /api/v1/clusters/{id}`); job browse/filter/sort/detail UI (M5–M6.1).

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

- Replace stub auth pages with real authentication flows.
- Add profile and resume workflows.
- Add application tracking.
- Add document-generation workflows.
- Add match explanation views.

> Shipped: job browse/filter/sort/detail UI (M6–M6.1).

### Operations and security

- Add authentication.
- Add backups and restore checks.
- Add rate limiting.
- Add observability dashboards.
- Add upload validation and security tests.
- Add deployment hardening for non-local environments.

## Planned API groups

Cluster endpoints are shipped (see [`service-apis.md`](service-apis.md)). These endpoint groups are not implemented yet:

```http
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
- ATS portal discovery & detection (Ashby/Lever/Greenhouse templated portals +
  pre-normalization detection). **Shipped** — see
  `superpowers/specs/2026-06-21-ats-portal-discovery-design.md`. Follow-ups:
  migrate the single-company ATS portals (smartrecruiters/teamtailor/personio)
  to the templated form; mark redirect `source_listing_refs` so the aggregator
  copy is not even re-fetched; add further ATS systems (Workable, etc.).

### Normalization

- LLM fallback extractor.
- Taxonomy canonicalization for category, skills, team, and department.
- Postgres full-text search fields and indexes.
- Validator-driven fallback behavior.
- DAG or topological ordering for extracted field dependencies.
- Additional extractor strategies such as `markdown_to_text`, `json_decode`, `xpath`, or `jmespath`.
- Moving hard-coded description Markdown assembly into portal YAML once the config surface is stable.

### Deduplication

- Recluster or repair jobs when matching logic changes.
- Company resolution: deterministic + guarded fuzzy (legal-suffix-aware
  name key, website-domain key with ATS denylist, rapidfuzz ≥95). **Shipped
  (Phase 1, forward-only)** — see
  `superpowers/specs/2026-06-21-company-dedup-design.md`.
- Semantic duplicate candidate search (Qdrant dependency).
- Optional LLM-assisted decisioning for ambiguous cases.
- Outbox sweeper for broker-down recovery.

> Shipped: `deduplicate_version` Celery task, `dedup_jobs` outbox, tiered matcher (M3).

### Canonical mapping review (human-in-the-loop)

A general review system spanning companies, enum values, and locations:

- Persist each canonical entity with its observed raw variants.
- Admin panel to visualize alternatives and confirm/split/edit mappings,
  including merging the company rows Phase 1 leaves split.
- Persist admin decisions and consult them first in resolution (feedback loop).

Supersedes "fuzzy employer matching beyond normalized company names" and
"cluster split/merge admin tooling."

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
