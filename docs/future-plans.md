# Future plans and deferred concepts

The single roadmap document: product ideas, planned modules, phased steps,
planned UX, and deferred technical options that are not part of the current
implemented application.

The current implementation is documented in the root `README.md` and
code-local README files. Treat the items below as planning material until
there is matching code and tests.

## Product scope ideas

- Job browsing over normalized postings.
- Resume upload and profile extraction.
- User-editable profile preferences and constraints.
- Job-to-profile matching with explanations.
- Application tracking.
- Grounded resume and cover-letter generation.
- User feedback capture for ranking quality.

## Planned components

Each planned component maps to a section below; empty package skeletons
exist only where noted. (Per-component "Planned" stubs under
`docs/components/` were folded into this table.)

| Component | Code home (planned) | Section |
|---|---|---|
| Resume & profile | `packages/documents` (shipped, M23) | Resume and profile |
| RAG / semantic indexing | — (Qdrant in Compose, `future` profile) | AI, RAG, and labeling |
| LLM labeling | — | AI, RAG, and labeling |
| Matching | `packages/matching` (empty skeleton) | Matching and model training |
| Model training / fine-tuning | `models/` (empty) | Model serving and fine-tuning |
| Application assistant & documents | `packages/documents` (resume/profile shipped M23; drafting/audits planned) | Application assistant and documents |
| Auth | — (Keycloak vars in `.env-example`, unwired) | Operations and security |
| Observability (metrics/traces) | — (OTEL/Prometheus/Grafana vars, unwired) | Operations and security |

## Planned application areas

### Job repository and browsing

- Add saved jobs and match explanations in the web app.
- Add manual URL import.
- Add semantic search over normalized postings (Qdrant dependency).
- Add semantic duplicate search after deterministic clustering is stable.

> Shipped: cluster search and detail APIs (`POST /api/v1/clusters/search`, `GET /api/v1/clusters/{id}`); job browse/filter/sort/detail UI (M5–M6.1).

### Resume and profile

- Index resume/profile chunks for retrieval.

> Shipped: resume upload (PDF/DOCX, `packages/documents`); layout-blind
> PDF/DOCX parsing; structured profile extraction via one LLM completion
> call (`ProfileExtractionPipeline`); review/edit UI at `/profile` (M23,
> migration `0012`).

### AI, RAG, and labeling

- Add retrieval pipelines with source chunk IDs.
- Add LLM labeling workflows for job-profile fit.
- Add evaluator checks for prompt and retrieval quality.

> Shipped: `packages/ai` versioned prompt library, `packages/llm_gateway`
> completion gateway, per-field `llm` extractor (M11–M12), and the
> post-dedup cluster enhancement stage in `packages/enhancement` (M15,
> reordered in M21).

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

Cluster endpoints are shipped (see the root `README.md`). Resume and
profile endpoints are also shipped: `POST /api/v1/resumes`,
`GET /api/v1/resumes/{resume_id}`, `GET/PATCH /api/v1/profiles/{profile_id}`,
and `POST /api/v1/profiles/{profile_id}/extract` (the planned
`POST /api/v1/profiles/extract` shipped as this per-profile re-extract
route instead — see the root `README.md`). These endpoint groups are not
implemented yet:

```http
POST /api/v1/jobs/import-url
POST /api/v1/jobs/sources/{source_id}/refresh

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

- job chunks
- profile chunks
- application chunks
- match labels
- match scores
- applications
- generated documents
- feedback events

Qdrant is available in Compose (behind the `future` profile), but these
collections are not part of the active product runtime yet.

## Planned UX

Product principles for the screens above (from the former UI/UX guidelines;
the shipped job-search UI is documented in `apps/web/README.md`):

- Make match quality understandable, not just numerical.
- Show evidence for every AI recommendation.
- Let users edit extracted profile data before using it for matching.
- Make generated documents reviewable before download or use.
- Avoid implying certainty when scores are model-estimated.

| Screen | Purpose |
|---|---|
| Dashboard | Show top matches, recent jobs, application pipeline, and system status. |
| Resume upload | Upload, parse, and review resume content. |
| Profile editor | Edit skills, goals, preferences, constraints, and target roles. |
| Job browser | Ranked and filterable job list. *(Shipped without ranking, M6.)* |
| Job detail | Match explanation, evidence, gaps, and actions. |
| Application assistant | Generate, audit, edit, and export application materials. |
| Application tracker | Track saved, applied, interview, rejected, and offer states. |

Each job detail page should show: overall score; technical, career-direction,
seniority, and location fit; strong matches; missing requirements; evidence
snippets from resume and job description; suggested preparation actions.

Visual design and accessibility: clean dashboard layout; dense but readable
tables; badges for skills/seniority/location/status; neutral colors for model
explanations; clear warning states for unsupported generated claims; full
keyboard access; high text contrast; never rely on color alone for score
meaning.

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

- Taxonomy canonicalization for category, skills, team, and department.
- Postgres full-text search fields and indexes.
- Validator-driven fallback behavior.
- DAG or topological ordering for extracted field dependencies.
- Additional extractor strategies such as `markdown_to_text`, `json_decode`, `xpath`, or `jmespath`.
- Moving hard-coded description Markdown assembly into portal YAML once the config surface is stable.
- Moving the remaining hard-coded portal quirks (`actiris-brussels` country/currency/locale defaults in `NormalizationPipeline`) into portal config.

### Deduplication

- Recluster or repair jobs when matching logic changes.
- Company resolution: deterministic + guarded fuzzy (legal-suffix-aware
  name key, website-domain key with ATS denylist, rapidfuzz ≥95). **Shipped
  (Phase 1, forward-only)** — see
  `superpowers/specs/2026-06-21-company-dedup-design.md`.
- Semantic duplicate candidate search (Qdrant dependency).
- Optional LLM-assisted decisioning for ambiguous cases.

> Shipped: `deduplicate_version` Celery task, `dedup_jobs` outbox, tiered
> matcher (M3); `drain_stalled_outboxes` beat task redriving all three
> outboxes for broker-down recovery (M15).

### Enhancement

- Field-level model overrides for the cluster gap-fill call.
- Confidence scores / human review for LLM-filled fields.

> Shipped: `packages/enhancement` post-dedup cluster gap-fill with a global
> document-level config (M15, extracted and reordered in M21).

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

## Milestone history and phased plan

Phases 1–2 and the job browsing portion of Phase 7 are complete, along with
the cross-cutting foundations below. Active product work can begin on
Phase 3 (semantic indexing) or Phase 4 (resume and profile).

### Cross-cutting foundations ✓

- [x] Ingestion producer/consumer decoupling: durable `scrape_jobs` queue, `ScrapeDispatchService` (lease/reclaim/rate-gate), per-listing `scrape_listing` task, `SpoolStore` for feed-split portals, dedicated `scraper-worker` container (M7, migrations `0005`/`0006`).
- [x] Shared structured logging: `jobfitengine_shared.logging` facade over loguru, per-component/per-domain plain-text files, env-configured levels, secret redaction, and correlation IDs propagated through FastAPI middleware and Celery signals (M8–M9.1). See ADR [`0002-structured-plain-text-logging.md`](decisions/0002-structured-plain-text-logging.md).
- [x] Global fuzzy-match configuration: three env knobs (`FUZZY_TITLE_THRESHOLD`, `FUZZY_ENUM_MAX_DIST`, `FUZZY_MIN_LENGTH`) wire shared defaults into the dedup title matcher and the normalization enum matcher (M10).
- [x] LLM completion gateway, versioned prompts, and first LLM extractor: `packages/llm_gateway`, versioned YAML prompt library in `packages/ai`, `llm` extractor strategy in `NormalizationPipeline`, full `CANONICAL_FIELD_COERCERS` registry (M11).
- [x] Per-prompt model selection: optional `model` field on `PromptTemplate`; resolution order prompt override → pipeline default → `DEFAULT_CHAT_MODEL` (default `free-llm-pool`, routed by LiteLLM to external providers; `ollama/qwen3:4b` and `ollama/llama3.1` remain registered for local serving) (M12).
- [x] Company deduplication (Phase 1): forward-only `CompanyResolver` run inline in `NormalizationService._upsert_company`; `companies.match_key`/`domain` columns (migration `0007`) (M13).
- [x] ATS portal discovery & detection: ATS registry with `match_ats`, pre-normalization `AtsDetectionService`, `companies.ats_portal`/`ats_slug` (migration `0008`), templated ATS boards per registered company (M13), six ATS portal templates (M16).
- [x] Pipeline package decoupling: `ingestion`/`normalization`/`deduplication` share code only through `shared`, enforced by an AST guard (M14), extended to app-layer public-API-only imports (M20).
- [x] Single-call LLM enhancement step gap-filling canonical fields (M15, migration `0009`); env-driven discovery scheduling via `dispatch_due_full_scans`/`dispatch_due_incremental_scans` (M17–M18); resumable per-page discovery persistence (M19, migration `0010`).
- [x] Module-boundary hardening: real package public APIs, declared first-party dependencies, silent-failure logging in ingestion infrastructure (M20).
- [x] Enhancement extracted to `packages/enhancement` and moved after deduplication: cluster-keyed `enhancer_jobs`, global document-level config, terminal `enhance_cluster` task (M21, migration `0011`). Pipeline: ingest → normalize → dedup → enhance.
- [x] Resume upload and profile extraction: `packages/documents` (layout-blind PDF/DOCX parsing, `ProfileExtractionPipeline`), `users`/`resumes`/`user_profiles`/`profile_versions`/`profile_sources` tables with a seeded default local user (auth not wired yet), `extract_profile` Celery task on a dedicated `documents` queue, `/api/v1/resumes` + `/api/v1/profiles` routes, and the `/profile` review/edit web page (M23, migration `0012`).

### Phase 1: Foundation ✓

- [x] Docker development environment; FastAPI health endpoint; Next.js landing page; PostgreSQL, Redis, Qdrant, MinIO, LiteLLM, Ollama, MLflow in Compose; CI via GitHub Actions ([`ci.yml`](../.github/workflows/ci.yml) runs `make lint`, `make test`, `make test-integration`).

### Phase 2: Job repository ✓

- [x] Job source model (ingestion M1, normalization M2, deduplication M3).
- [ ] Manual URL import.
- [x] Portal drivers: JSON API, HTML, Playwright, RSS (+ filesystem and S3/MinIO stores).
- [x] Raw + normalized storage (Postgres + MinIO), job versioning (`job_versions` with `content_hash` uniqueness).
- [x] Deterministic deduplication (tiered URL → fingerprint → fuzzy-title matcher, `job_clusters`).

### Phase 2.5: Cluster search and job browsing UI ✓ (M5–M6.1)

- [x] Cluster search and detail API; additive filters (keyword, remote policy, employment type, portal, skills include/exclude, exclude-unknown); Next.js cluster feed with filter bar, advanced filters sheet, sort, pagination; cluster detail overlay; portal icons.

### Phase 3: Semantic indexing

- [ ] Chunking for job descriptions; embeddings through the AI package; vectors in Qdrant; semantic duplicate candidate search; retrieval tests.

### Phase 4: Resume and profile

- [x] Resume upload; PDF/DOCX parsing; structured profile extraction; profile review/edit UI (`packages/documents`, migration `0012`, M23).
- [ ] Resume chunk indexing.

### Phase 5: LLM labeling

- [ ] Scoring rubric; LangGraph labeling workflow; labels stored with prompt and model version; evaluator checks; labeled job sample.

### Phase 6: Ranking model

- [ ] Feature generation; baseline model; MLflow experiment tracking; DVC datasets; batch scoring.

### Phase 7: Job browsing UI enhancements

- [ ] Saved jobs; match explanation page; user feedback capture.

### Phase 8: Application assistant

- [ ] Tailored resume draft; cover letter; unsupported-claim audit; ATS keyword coverage check; stored generated documents.

### Phase 9: Self-hosting and fine-tuning

- [ ] vLLM service; fine-tuning data export; one narrow task first (job extraction); base-vs-tuned evals.

### Phase 10: Operations hardening

- [ ] Auth; backups; rate limiting; observability dashboards; security scan and upload validation.

## Detailed design references

- [`components/`](components/) — deep-dives for the shipped pipeline stages
- [`superpowers/specs/`](superpowers/specs/) and [`superpowers/plans/`](superpowers/plans/) — historical designs
