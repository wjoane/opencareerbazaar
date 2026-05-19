# System architecture

 Status: Partially implemented.

`jobfitengine.com` is organized as a modular monolith with background workers and shared domain packages. This keeps the first implementation approachable while preserving clean service boundaries.

The current runtime implements backend ingestion, normalization, raw artifact storage, canonical job persistence, and a deterministic deduplication backend service/schema. Product HTTP APIs, product UI screens, RAG, LLM labeling, ranking, application assistance, and authentication are planned.

## Current runtime

```mermaid
flowchart TD
    subgraph Sources
        Boards[Configured job portals]
    end

    subgraph Backend
        Web[Next.js placeholder]
        API[FastAPI API<br/>GET /health]
        Worker[Celery Workers]
        Scheduler[Celery Beat]
        Ingestion[Ingestion service]
        Normalization[Normalization service]
        Dedup[Deduplication service<br/>not worker-wired]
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
| Web app | Placeholder Next.js app. Product screens are planned. |
| API | FastAPI application with `GET /health`; product routes are planned. |
| Worker | Celery beat/workers for ingestion dispatch and normalization tasks. Deduplication has a backend service but no registered worker task yet. |
| PostgreSQL | Transactional state and versioned domain records. |
| Qdrant | Available in Compose; semantic retrieval is planned. |
| MinIO | Raw job artifacts today; uploads, generated documents, and model artifacts are planned. |
| LiteLLM | Available in Compose; feature model calls are planned. |
| MLflow | Available in Compose; ranking experiments are planned. |

## Design choices

- Start with a modular monolith instead of microservices.
- Keep all model calls behind `packages/ai/llm_gateway`.
- Use LangGraph only for multi-step stateful workflows.
- Use deterministic tests with fake LLM clients.
- Store raw, normalized, labeled, and generated data separately.
