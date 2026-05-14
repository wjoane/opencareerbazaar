# Implementation steps

## Phase 1: Foundation

- Create Docker development environment.
- Add FastAPI health endpoint.
- Add Next.js landing page.
- Add PostgreSQL, Redis, Qdrant, MinIO, LiteLLM, Ollama, and MLflow.
- Add CI checks for linting and tests.

## Phase 2: Job repository

- Implement job source model.
- Implement manual URL import.
- Implement one static page parser.
- Store raw and normalized jobs.
- Add job versioning.
- Add basic deterministic deduplication.

## Phase 3: Semantic indexing

- Add chunking for job descriptions.
- Add embeddings through the AI package.
- Store vectors in Qdrant.
- Add semantic duplicate candidate search.
- Add retrieval tests.

## Phase 4: Resume and profile

- Add resume upload.
- Parse PDF and DOCX.
- Extract profile with structured LLM output.
- Add profile review and edit UI.
- Index resume chunks for retrieval.

## Phase 5: LLM labeling

- Define scoring rubric.
- Implement LangGraph labeling workflow.
- Store labels with prompt and model version.
- Add evaluator checks.
- Label a sample of jobs.

## Phase 6: Ranking model

- Generate features.
- Train baseline model.
- Track experiments in MLflow.
- Store feature datasets with DVC.
- Batch score active jobs.

## Phase 7: Job browsing UI

- Build ranked job browser.
- Add filters and saved jobs.
- Add match explanation page.
- Collect user feedback.

## Phase 8: Application assistant

- Generate tailored resume draft.
- Generate cover letter.
- Add unsupported-claim audit.
- Add ATS keyword coverage check.
- Store generated documents.

## Phase 9: Self-hosting and fine-tuning

- Add vLLM service for production-style serving.
- Add fine-tuning data export.
- Fine-tune one narrow task first, preferably job extraction.
- Compare base model and fine-tuned model with evals.

## Phase 10: Operations hardening

- Add auth.
- Add backups.
- Add rate limiting.
- Add observability dashboards.
- Add security scan and upload validation.
