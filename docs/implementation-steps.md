# Implementation steps

Phases 1–2 and the job browsing portion of Phase 7 are complete, along with the cross-cutting foundations below. Active product work can begin on Phase 3 (semantic indexing) or Phase 4 (resume and profile).

## Cross-cutting foundations ✓

These milestones harden the shipped pipeline rather than adding a new product phase.

- [x] Ingestion producer/consumer decoupling: durable `scrape_jobs` queue, `ScrapeDispatchService` (lease/reclaim/rate-gate), per-listing `scrape_listing` task, `SpoolStore` for feed-split portals, dedicated `scraper-worker` container (M7, migrations `0005`/`0006`).
- [x] Shared structured logging: `jobfitengine_shared.logging` facade over loguru, per-component/per-domain plain-text files, env-configured levels, secret redaction, and correlation IDs propagated through FastAPI middleware and Celery signals (M8–M9.1). See ADR [`0002-structured-plain-text-logging.md`](decisions/0002-structured-plain-text-logging.md).
- [x] Global fuzzy-match configuration: three env knobs (`FUZZY_TITLE_THRESHOLD`, `FUZZY_ENUM_MAX_DIST`, `FUZZY_MIN_LENGTH`) wire shared defaults into the dedup title matcher and the normalization enum matcher; no per-field overrides are accepted (M10). See [`docs/superpowers/plans/2026-06-04-global-fuzzy-config.md`](superpowers/plans/2026-06-04-global-fuzzy-config.md).
- [x] LLM completion gateway, versioned prompts, and first LLM extractor: `packages/llm_gateway` (`CompletionClient` Protocol, `LiteLLMCompletionClient`, `DeterministicFakeCompletionClient`); versioned YAML prompt library in `packages/ai` (input-contract + output-schema + refusal-condition per prompt); `llm` extractor strategy wired into `NormalizationPipeline` as an optional dependency; full `CANONICAL_FIELD_COERCERS` registry so any extractor can fill any canonical field (M11). See [`docs/superpowers/plans/2026-06-05-llm-extractor.md`](superpowers/plans/2026-06-05-llm-extractor.md).
- [x] Per-prompt model selection: optional `model` field on `PromptTemplate`; `LLMExtractor` resolves prompt override → pipeline default → `DEFAULT_CHAT_MODEL`; `ollama/qwen3:4b` registered in LiteLLM and set as the system default (alongside `ollama/llama3.1`) (M12). See [`docs/superpowers/plans/2026-06-06-per-prompt-model-override.md`](superpowers/plans/2026-06-06-per-prompt-model-override.md).
- [x] Company deduplication (Phase 1): forward-only `CompanyResolver` (domain-exact minus ATS denylist → legal-suffix-aware `match_key`-exact → guarded fuzzy ≥95, ambiguity never auto-merges) run inline in `NormalizationService._upsert_company`; new non-unique `companies.match_key`/`domain` columns (migration `0007_company_match_keys`) while `name_canonical` stays the unique guard (M13). See [`docs/superpowers/plans/2026-06-21-company-dedup.md`](superpowers/plans/2026-06-21-company-dedup.md).
- [x] ATS portal discovery & detection: ATS registry (`ashby`/`lever`/`greenhouse`) with `match_ats` URL→`(system, slug)`; the dedup domain denylist is derived from it; a pre-normalization `AtsDetectionService` registers `companies.ats_portal`/`ats_slug` (migration `0008_company_ats_fields`) and marks the aggregator copy `skipped`; discovery materializes one templated ATS board per registered company (M13). See [`docs/superpowers/plans/2026-06-21-ats-portal-discovery.md`](superpowers/plans/2026-06-21-ats-portal-discovery.md).

## Phase 1: Foundation ✓

- [x] Create Docker development environment.
- [x] Add FastAPI health endpoint.
- [x] Add Next.js landing page.
- [x] Add PostgreSQL, Redis, Qdrant, MinIO, LiteLLM, Ollama, and MLflow.
- [x] Add CI checks for linting and tests (GitHub Actions: [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs `make lint`, `make test`, and `make test-integration` against the Docker core stack).

## Phase 2: Job repository ✓

- [x] Implement job source model (ingestion M1, normalization M2, deduplication M3).
- [ ] Implement manual URL import.
- [x] Implement one static page parser (JSON API, HTML, Playwright, RSS, filesystem, S3/MinIO drivers).
- [x] Store raw and normalized jobs (Postgres + MinIO, canonical schema migration).
- [x] Add job versioning (`job_versions` with `content_hash` uniqueness).
- [x] Add basic deterministic deduplication (tiered URL → fingerprint → fuzzy-title matcher, `job_clusters`).

## Phase 2.5: Cluster search and job browsing UI ✓ (M5–M6.1)

- [x] Cluster search and detail API (`POST /api/v1/clusters/search`, `GET /api/v1/clusters/{id}`).
- [x] Additive filters: keyword, remote policy, employment type, portal, skills include/exclude, exclude-unknown.
- [x] Next.js job search UI: cluster feed, primary filter bar, advanced filters sheet, sort, pagination.
- [x] Cluster detail overlay via Next.js intercepting routes.
- [x] Portal icons.

## Phase 3: Semantic indexing

- [ ] Add chunking for job descriptions.
- [ ] Add embeddings through the AI package.
- [ ] Store vectors in Qdrant.
- [ ] Add semantic duplicate candidate search.
- [ ] Add retrieval tests.

## Phase 4: Resume and profile

- [ ] Add resume upload.
- [ ] Parse PDF and DOCX.
- [ ] Extract profile with structured LLM output.
- [ ] Add profile review and edit UI.
- [ ] Index resume chunks for retrieval.

## Phase 5: LLM labeling

- [ ] Define scoring rubric.
- [ ] Implement LangGraph labeling workflow.
- [ ] Store labels with prompt and model version.
- [ ] Add evaluator checks.
- [ ] Label a sample of jobs.

## Phase 6: Ranking model

- [ ] Generate features.
- [ ] Train baseline model.
- [ ] Track experiments in MLflow.
- [ ] Store feature datasets with DVC.
- [ ] Batch score active jobs.

## Phase 7: Job browsing UI enhancements

- [ ] Add saved jobs.
- [ ] Add match explanation page.
- [ ] Collect user feedback.

## Phase 8: Application assistant

- [ ] Generate tailored resume draft.
- [ ] Generate cover letter.
- [ ] Add unsupported-claim audit.
- [ ] Add ATS keyword coverage check.
- [ ] Store generated documents.

## Phase 9: Self-hosting and fine-tuning

- [ ] Add vLLM service for production-style serving.
- [ ] Add fine-tuning data export.
- [ ] Fine-tune one narrow task first, preferably job extraction.
- [ ] Compare base model and fine-tuned model with evals.

## Phase 10: Operations hardening

- [ ] Add auth.
- [ ] Add backups.
- [ ] Add rate limiting.
- [ ] Add observability dashboards.
- [ ] Add security scan and upload validation.
