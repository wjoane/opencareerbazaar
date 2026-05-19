# Sequence diagrams

## Job ingestion (shipped)

The reusable `IngestionPipeline` runs in process. The API/Celery layer wraps it with Postgres state, S3/MinIO artifact storage, and `normalizer_jobs` outbox rows.

```mermaid
sequenceDiagram
    participant Worker as CLI demo / Celery worker
    participant DB as PostgreSQL
    participant Pipeline as IngestionPipeline
    participant Discovery as DiscoveryService
    participant HTTP as HttpClient / ListingPageBrowser
    participant Driver as Scraper Driver (json_api | html | playwright)
    participant Store as RawArtifactStore (filesystem | S3)

    Worker->>DB: create ingestion run
    Worker->>Pipeline: run_full(portal)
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
    Pipeline-->>Worker: PipelineResult (counts + snapshots + failures)
    Worker->>DB: upsert listing refs, snapshots, normalizer_jobs
```

## Job normalization (shipped)

```mermaid
sequenceDiagram
    participant Worker
    participant Postgres
    participant Store as RawArtifactStore
    participant Pipeline as NormalizationPipeline
    participant Service as NormalizationService

    Worker->>Postgres: lock queued normalizer_jobs row
    Worker->>Store: load raw snapshot envelope
    Worker->>Pipeline: normalize(raw envelope, portal config)
    Pipeline-->>Worker: NormalizedJobVersion
    Worker->>Service: persist(normalized version)
    Service->>Postgres: upsert companies/jobs/job_versions/locations/languages
    Worker->>Postgres: mark normalizer job completed
```

## Deduplication backend (partially implemented)

The SQLAlchemy service and schema exist. The worker task that creates/drains `dedup_jobs` is still planned.

```mermaid
sequenceDiagram
    participant Caller as Future worker/admin command
    participant Service as DeduplicationService
    participant Matcher as TieredMatcher
    participant Merge as RecencyFillStrategy
    participant Postgres

    Caller->>Service: deduplicate_version(job_version_id)
    Service->>Postgres: lock dedup_jobs row
    Service->>Matcher: find_or_create(version)
    Matcher->>Postgres: query URL/fingerprint/fuzzy-title candidates
    Matcher-->>Service: cluster + match reason
    Service->>Merge: merge current cluster members
    Merge-->>Service: merged cluster snapshot
    Service->>Postgres: update job cluster, member count, locations, languages
    Service->>Postgres: mark dedup job done
```

## LLM labeling (planned)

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

## Application assistant (planned)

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
