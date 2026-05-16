# Sequence diagrams

## Job ingestion (shipped)

The current `IngestionPipeline` runs in-process and stops at raw
artifacts on disk. Normalisation, dedup, and the Postgres/Qdrant fan-out
are separate components and remain deferred.

```mermaid
sequenceDiagram
    participant CLI as CLI demo / (future) Celery worker
    participant Pipeline as IngestionPipeline
    participant Discovery as DiscoveryService
    participant HTTP as HttpClient / ListingPageBrowser
    participant Driver as Scraper Driver (json_api | html | playwright)
    participant Store as FilesystemArtifactStore

    CLI->>Pipeline: run_full(portal)
    Pipeline->>Discovery: run_full(portal)
    Discovery->>HTTP: GET start_urls (and follow pagination)
    HTTP-->>Discovery: HttpResponse(s)
    Discovery-->>Pipeline: list[DiscoveredListing] (dedup by external_id)
    loop per listing
        Pipeline->>Driver: scrape(job, portal)
        Driver->>HTTP: fetch detail (or reuse cached board / browser tab)
        HTTP-->>Driver: HttpResponse
        Driver-->>Pipeline: RawScrapeResult (raw dict + content_hash + source_trace)
        Pipeline->>Store: put(result)
        Store-->>Pipeline: RawSnapshot(storage_key)
    end
    Pipeline-->>CLI: PipelineResult (counts + snapshots + failures)
```

## Job ingestion (planned downstream)

```mermaid
sequenceDiagram
    participant Worker
    participant Normalizer
    participant Dedup
    participant Postgres
    participant Qdrant

    Worker->>Worker: consume normalizer queue (raw snapshot key)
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
