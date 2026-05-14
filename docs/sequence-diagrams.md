# Sequence diagrams

## Job ingestion

```mermaid
sequenceDiagram
    participant Scheduler
    participant Worker
    participant SourceAdapter
    participant Normalizer
    participant Dedup
    participant Postgres
    participant Qdrant

    Scheduler->>Worker: enqueue ingest_source(source_id)
    Worker->>SourceAdapter: fetch postings
    SourceAdapter-->>Worker: raw postings
    Worker->>Normalizer: normalize(raw posting)
    Normalizer-->>Worker: normalized job
    Worker->>Dedup: find and decide duplicates
    Dedup->>Postgres: query exact candidates
    Dedup->>Qdrant: query semantic candidates
    Dedup-->>Worker: dedup decision
    Worker->>Postgres: store job and version
    Worker->>Qdrant: index chunks
```

## LLM labeling

```mermaid
sequenceDiagram
    participant Worker
    participant LabelGraph as LangGraph Labeling Workflow
    participant ProfileRetriever
    participant JobRetriever
    participant LLMGateway
    participant Postgres

    Worker->>LabelGraph: label(profile_id, job_id)
    LabelGraph->>ProfileRetriever: retrieve resume evidence
    ProfileRetriever-->>LabelGraph: profile chunks
    LabelGraph->>JobRetriever: retrieve job evidence
    JobRetriever-->>LabelGraph: job chunks
    LabelGraph->>LLMGateway: structured label request
    LLMGateway-->>LabelGraph: validated JSON label
    LabelGraph->>Postgres: store match label
```

## Application assistant

```mermaid
sequenceDiagram
    participant User
    participant Web
    participant API
    participant AssistantGraph as LangGraph Application Workflow
    participant Retriever
    participant LLMGateway
    participant Postgres
    participant ObjectStorage

    User->>Web: request tailored application package
    Web->>API: POST /applications/{id}/generate
    API->>AssistantGraph: start workflow
    AssistantGraph->>Retriever: retrieve job and profile evidence
    Retriever-->>AssistantGraph: grounded context
    AssistantGraph->>LLMGateway: generate resume draft
    AssistantGraph->>LLMGateway: audit unsupported claims
    AssistantGraph->>LLMGateway: generate cover letter
    AssistantGraph->>ObjectStorage: store documents
    AssistantGraph->>Postgres: update application package status
    API-->>Web: generation status
```
