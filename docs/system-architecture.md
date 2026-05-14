# System architecture

`jobfitengine.com` is organized as a modular monolith with background workers and shared domain packages. This keeps the first implementation approachable while preserving clean service boundaries.

## Architecture diagram

```mermaid
flowchart TD
    subgraph Sources
        Manual[Manual URL Import]
        RSS[RSS Feeds]
        Career[Company Career Pages]
        Boards[Job Boards]
    end

    subgraph Backend
        API[FastAPI API]
        Worker[Celery Workers]
        Scheduler[Celery Beat]
    end

    subgraph AI
        LC[LangChain Services]
        LG[LangGraph Workflows]
        Lite[LiteLLM Gateway]
        Ollama[Ollama]
        VLLM[vLLM]
    end

    subgraph Data
        PG[(PostgreSQL)]
        QD[(Qdrant)]
        Redis[(Redis)]
        MinIO[(MinIO)]
        MLflow[(MLflow)]
    end

    Web[Next.js Web App] --> API
    Scheduler --> Worker
    Manual --> Worker
    RSS --> Worker
    Career --> Worker
    Boards --> Worker
    Worker --> PG
    Worker --> QD
    Worker --> MinIO
    API --> PG
    API --> QD
    API --> Redis
    API --> MinIO
    API --> LC
    LC --> LG
    LG --> Lite
    Lite --> Ollama
    Lite --> VLLM
    Worker --> MLflow
```

## Service boundaries

| Service | Boundary |
|---|---|
| Web app | Presentation, navigation, forms, tables, user workflow screens. |
| API | HTTP contracts, auth, request validation, service orchestration. |
| Worker | Crawling, parsing, scoring, labeling, document generation, scheduled jobs. |
| PostgreSQL | Transactional state and versioned domain records. |
| Qdrant | Embeddings and semantic retrieval. |
| MinIO | Raw HTML, uploaded resumes, generated documents, model artifacts. |
| LiteLLM | Unified model gateway. |
| MLflow | Experiment tracking and model registry. |

## Design choices

- Start with a modular monolith instead of microservices.
- Keep all model calls behind `packages/ai/llm_gateway`.
- Use LangGraph only for multi-step stateful workflows.
- Use deterministic tests with fake LLM clients.
- Store raw, normalized, labeled, and generated data separately.
