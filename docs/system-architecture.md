# System architecture

Status: Partially implemented.

`jobfitengine.com` is organized as a modular monolith with background workers and shared domain packages. This keeps the first implementation approachable while preserving clean service boundaries.

The current runtime implements backend ingestion, normalization (deterministic + optional LLM extraction via the completion gateway), raw artifact storage, canonical job persistence, forward-only company resolution, a pre-normalization ATS detection stage with templated ATS-board discovery, deterministic deduplication, cluster search and detail APIs, a functional job search web UI, and resume upload with LLM-based structured profile extraction (M23). RAG, LLM labeling, ranking, application assistance, and authentication are planned.

## Current runtime

```mermaid
flowchart TD
    subgraph Sources
        Boards[Configured job portals]
    end

    subgraph Backend
        Web[Next.js job search UI]
        API[FastAPI API<br/>GET /health<br/>POST /api/v1/clusters/search<br/>GET /api/v1/clusters/{id}]
        Worker[Celery Workers]
        Scheduler[Celery Beat]
        Ingestion[Ingestion service]
        Normalization[Normalization service]
        Dedup[Deduplication service<br/>deduplicate_version task]
    end

    subgraph Data
        PG[(PostgreSQL)]
        Redis[(Redis)]
        MinIO[(MinIO / S3 raw artifacts)]
    end

    Web --> API
    Scheduler --> Worker
    Boards --> Worker
    Worker --> Ingestion
    Ingestion --> MinIO
    Ingestion --> PG
    Ingestion --> Worker
    Worker --> Normalization
    Normalization --> PG
    Dedup -. internal service/schema .-> PG
    API --> PG
    API --> Redis
    Worker --> Redis
```

## Planned extensions

The local Compose stack also defines Qdrant, LiteLLM, Ollama, and MLflow. They are present for upcoming feature work, but product code does not yet use them for retrieval, labeling, ranking, or document generation.

```mermaid
flowchart TD
    Web[Product web app] --> API[FastAPI product APIs]
    API --> PG[(PostgreSQL)]
    API --> QD[(Qdrant)]
    API --> AI[AI service layer]
    AI --> LG[LangGraph workflows]
    LG --> Lite[LiteLLM gateway]
    Lite --> Ollama[Ollama]
    Lite -. planned .-> VLLM[vLLM]
    Worker[Celery workers] --> QD
    Worker --> MLflow[(MLflow)]
```

## Service boundaries

| Service | Current boundary |
|---|---|
| Web app | Next.js job search UI with cluster feed, primary and advanced filters, sort, pagination, and cluster detail overlay. |
| API | FastAPI application with `GET /health`, `POST /api/v1/clusters/search`, `GET /api/v1/clusters/{cluster_id}`, `POST /api/v1/resumes` + `GET/DELETE /api/v1/resumes/{id}`, and `GET/PATCH /api/v1/profiles/{id}` + `POST /api/v1/profiles/{id}/extract` (M23). Matching and application routes are planned. |
| Worker | Celery beat/workers for ingestion (M7 decoupled): `dispatch_due_full_scans`, `dispatch_due_incremental_scans`, `run_portal_full_discovery`, `run_portal_incremental_discovery`, `dispatch_due_scrape_jobs`, `scrape_listing`; normalization: `normalize_listing`; deduplication: `deduplicate_version`; enhancement: `enhance_cluster` (post-dedup, M21); documents: `extract_profile` on a dedicated `documents` queue (M23); safety net: `drain_stalled_outboxes`. |
| PostgreSQL | Transactional state and versioned domain records, including user-owned resumes/profiles (M23). |
| Qdrant | Available in Compose; semantic retrieval is planned. |
| MinIO | Raw job artifacts and uploaded resume files (`s3_bucket_documents`, M23); generated documents and model artifacts are planned. |
| LiteLLM | Completion calls active via `packages/llm_gateway` (M11), consumed by both cluster enhancement and profile extraction (`packages/documents`, M23). Default model `free-llm-pool`, which routes to **external providers** (OpenRouter/Gemini via `infra/litellm/config.yaml`, keys: `OPENROUTER_API_KEY`/`GEMINI_API_KEY`); `ollama/qwen3:4b` and `ollama/llama3.1` are registered for local serving and selectable per prompt (M12). Embedding and labeling calls planned. |
| MLflow | Available in Compose; ranking experiments are planned. |

## Design choices

- Start with a modular monolith instead of microservices.
- Keep all model calls behind `packages/llm_gateway`.
- Use LangGraph only for multi-step stateful workflows.
- Use deterministic tests with fake LLM clients.
- Store raw, normalized, labeled, and generated data separately.
