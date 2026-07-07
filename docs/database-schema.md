# Database schema

Status: Partially implemented.

The current relational schema is defined by Alembic migrations `0001_ingestion_state` through `0012_users_resumes_profiles` (`0009_enhancer_jobs` introduced the enhancement outbox, `0010_ingestion_run_resume_state` the resumable-discovery cursor, `0011` rekeyed `enhancer_jobs` onto `job_clusters` for the M21 pipeline reorder, and `0012` added ownership plus resume/profile storage for the M23 resume upload and profile extraction feature). It stores ingestion state, canonical normalized jobs, deterministic deduplication clusters, company identity/ATS resolution keys, cluster enhancement bookkeeping, and user-owned resumes/profiles. Qdrant is available in Compose, but product retrieval collections are planned.

## Current entities

| Entity | Purpose |
|---|---|
| `ingestion_portals` | Validated portal identity and last config hash. |
| `ingestion_runs` | Full, incremental, and rescrape run lifecycle state. |
| `source_listing_refs` | Durable per-portal listing identity and active/inactive state. |
| `scrape_jobs` | Durable scrape queue: one row per listing per run, with `kind` (`remote`/`spool`), `input_ref`, lease columns, and retry backoff. |
| `raw_listing_snapshots` | Raw artifact pointers, content hash, driver, HTTP status, and source trace. |
| `normalizer_jobs` | Outbox rows consumed by the normalization worker. |
| `companies` | Canonical employer records produced by normalization. |
| `jobs` | One canonical job record per source listing, with optional dedup cluster membership. |
| `job_versions` | Historical normalized versions of a source job posting. |
| `job_locations` | Multi-valued locations per `job_versions` row. |
| `job_languages` | Per-language requirements per `job_versions` row. |
| `job_clusters` | Cross-portal merged display records produced by deduplication. |
| `job_cluster_locations` | Merged location rows for a cluster. |
| `job_cluster_languages` | Merged language rows for a cluster. |
| `dedup_jobs` | Outbox rows for deduplicating a normalized job version. |
| `enhancer_jobs` | Cluster-keyed outbox rows for the terminal LLM enhancement stage (M21). |
| `users` | Owning account for resumes and profiles. Auth is not wired yet: a single default local user is seeded by migration `0012` and all API operations attach to it (M23). |
| `resumes` | One uploaded resume file per row: original filename/content type/size, MinIO `storage_key`, parsed plain text, parse status/error (M23). |
| `user_profiles` | One editable candidate profile per row: `name`, extraction/review `status`, owning `user_id` (M23). |
| `profile_versions` | Append-only history of a profile's structured data (`ProfileData` JSONB), tagged `extraction` or `manual_edit`, optionally tracing back to the source resume (M23). |
| `profile_sources` | Many-to-many join recording which resumes have contributed to a profile, for future multi-resume merge (M23). |

## Current ER diagram

```mermaid
erDiagram
    ingestion_portals ||--o{ ingestion_runs : records
    ingestion_portals ||--o{ source_listing_refs : owns
    source_listing_refs ||--o{ scrape_jobs : schedules
    source_listing_refs ||--o{ raw_listing_snapshots : snapshots
    raw_listing_snapshots ||--o{ normalizer_jobs : queues

    companies ||--o{ jobs : employs
    source_listing_refs ||--o| jobs : normalizes_to
    jobs ||--o{ job_versions : versions
    job_versions ||--o{ job_locations : has
    job_versions ||--o{ job_languages : requires

    job_clusters ||--o{ jobs : groups
    job_clusters ||--o{ job_cluster_locations : has
    job_clusters ||--o{ job_cluster_languages : requires
    job_versions ||--o| dedup_jobs : queues
    job_clusters ||--o| enhancer_jobs : queues

    users ||--o{ resumes : uploads
    users ||--o{ user_profiles : owns
    user_profiles ||--o{ profile_versions : versions
    user_profiles ||--o{ profile_sources : sources
    resumes ||--o{ profile_sources : contributes_to
    resumes ||--o{ profile_versions : extracted_from
```

## Important constraints

- `source_listing_refs` is unique by `(portal_uid, external_id)` and `(portal_uid, canonical_url)`.
- `jobs` is unique by `(portal_uid, external_id)` and has one `source_listing_ref_uid`.
- `job_versions` is unique by `(job_id, content_hash)`.
- Only one current `job_versions` row per job is allowed by a partial unique index in migration `0002_canonical_schema`.
- `job_versions` stores both `fingerprint_hash` and `fingerprint_loose` for deterministic deduplication.
- `jobs.cluster_id` and `jobs.cluster_match_reason` record dedup cluster membership.
- `dedup_jobs.job_version_id` is unique so one version has at most one queued dedup job.
- `enhancer_jobs.cluster_id` is unique (FK to `job_clusters`, CASCADE) so one cluster has at most one enhancement outbox row; deduplication re-queues it in place on every snapshot re-merge.
- `job_clusters.enhanced_at` / `enhancer_version` / `enhancement_metadata` (JSONB) record when, by which enhancer, and with what per-field provenance the cluster was last gap-filled (migration `0011`).
- `ingestion_runs.resume_state` (JSONB, migration `0010`) persists the per-page discovery cursor so a killed run resumes instead of restarting.
- `companies.name_canonical` is the unique insert/race guard. `companies.match_key` (legal-suffix-aware name key) and `companies.domain` (website host) are non-unique resolution keys added in `0007_company_match_keys`, so forward-only company resolution can reuse a row without merging existing duplicates.
- `companies.ats_portal` / `companies.ats_slug` (migration `0008_company_ats_fields`, indexed by `(ats_portal, ats_slug)`) record the applicant-tracking system and per-board slug that owns an employer's authoritative postings.
- `normalizer_jobs.status` adds a `skipped` value (free-text `String(32)`, no migration) for listings whose employer is ingested via an ATS board instead.
- `resumes.storage_key` points at the raw file in the `s3_bucket_documents` MinIO bucket; `resumes.parse_status`/`parse_error` record layout-blind text-extraction outcome (`ResumeParseError` reason codes from `packages/documents`).
- `user_profiles.status` (`empty`/`extracting`/`extraction_failed`/`ready`) tracks the async `extract_profile` Celery task; the current data lives in the highest-`version` `profile_versions` row for that profile (`uq_profile_versions_profile_version` on `(profile_id, version)`).
- `profile_versions.source` distinguishes an LLM `extraction` from a user `manual_edit`; `source_resume_id` is `SET NULL` on resume deletion so version history survives it.
- Soft delete: `resumes.deleted_at` / `user_profiles.deleted_at` follow the repo's no-hard-delete convention for user-owned data.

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

## Planned Qdrant collections

| Collection | Payload fields |
|---|---|
| `job_chunks` | `job_id`, `job_version_id`, `chunk_type`, `source_url`, `created_at` |
| `profile_chunks` | `user_profile_id`, `resume_id`, `section`, `created_at` |
| `application_chunks` | `application_id`, `document_id`, `document_type`, `created_at` |

## Deduplication tables (migration 0003)

- `job_clusters` — merged canonical record per cluster. Flat columns
  mirror the display-relevant subset of `job_versions`.
- `job_cluster_locations` — distinct (country, region, city) locations
  across the cluster's members.
- `job_cluster_languages` — distinct (language, requirement, level)
  rows across the cluster's members.
- `dedup_jobs` — outbox row per `job_versions` insert; drained by the
  `deduplicate_version` Celery task.

`jobs.cluster_id` joins back to `job_clusters`; `jobs.cluster_match_reason`
records which tier of the deterministic matcher placed this Job in the
cluster. Membership is frozen at first dedup; the snapshot on
`job_clusters` is refreshed on every member's new version.

New enums: `match_reason_enum`, `dedup_job_status_enum`.
New `job_versions` column: `fingerprint_loose` (title + company +
country + city; drops salary noise to power the tier-3 matcher).

## Migration policy

- All schema changes must use Alembic.
- Use UTC timestamps.
- Use soft delete or status fields for user-owned data.
- Keep raw source content available for debugging and reprocessing.
