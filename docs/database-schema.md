# Database schema

The relational database stores transactional data, while Qdrant stores vector embeddings for semantic retrieval.

## Core entities

| Entity | Purpose |
|---|---|
| `users` | User accounts and profile ownership. |
| `resumes` | Uploaded resume metadata. |
| `user_profiles` | Structured profile extracted from resume and questionnaire. |
| `job_sources` | Configured job source definitions. |
| `jobs` | Canonical deduplicated job records. |
| `job_versions` | Historical versions of a job posting. |
| `job_source_links` | Source-specific references for canonical jobs. |
| `companies` | Deduplicated employers, FK target for `jobs`. |
| `job_locations` | Multi-valued locations per `job_versions` row. |
| `job_languages` | Per-language requirements per `job_versions` row (CEFR levels). |
| `job_chunks` | Chunk metadata for indexed job text. |
| `match_labels` | LLM-generated labels for job-profile pairs. |
| `match_scores` | Model-generated scores for active jobs. |
| `applications` | User application pipeline records. |
| `generated_documents` | Resume variants and cover letters. |
| `feedback_events` | User feedback used for future ranking. |

## ER diagram

```mermaid
erDiagram
    users ||--o{ resumes : uploads
    users ||--o{ user_profiles : owns
    users ||--o{ applications : tracks
    users ||--o{ feedback_events : creates

    resumes ||--o{ user_profiles : extracts
    job_sources ||--o{ job_source_links : provides
    jobs ||--o{ job_versions : versions
    jobs ||--o{ job_source_links : appears_on
    jobs ||--o{ job_chunks : indexed_as
    jobs ||--o{ match_labels : labeled
    jobs ||--o{ match_scores : scored
    jobs ||--o{ applications : applied_to

    user_profiles ||--o{ match_labels : labeled_against
    user_profiles ||--o{ match_scores : scored_against
    applications ||--o{ generated_documents : contains
```

## Suggested table fields

### `jobs`

- `id uuid primary key`
- `canonical_title text`
- `company_name text`
- `location_text text`
- `remote_policy text`
- `seniority text`
- `employment_type text`
- `status text`
- `first_seen_at timestamptz`
- `last_seen_at timestamptz`
- `created_at timestamptz`
- `updated_at timestamptz`

### `job_versions`

- `id uuid primary key`
- `job_id uuid references jobs(id)`
- `source_url text`
- `content_hash text`
- `title text`
- `description_raw text`
- `description_clean text`
- `requirements jsonb`
- `responsibilities jsonb`
- `skills jsonb`
- `seen_at timestamptz`

### `match_labels`

- `id uuid primary key`
- `user_profile_id uuid references user_profiles(id)`
- `job_id uuid references jobs(id)`
- `prompt_version text`
- `model_name text`
- `overall_score int`
- `technical_fit int`
- `career_direction_fit int`
- `seniority_fit int`
- `location_fit int`
- `missing_requirements jsonb`
- `strong_matches jsonb`
- `reasoning_summary text`
- `created_at timestamptz`

## Qdrant collections

| Collection | Payload fields |
|---|---|
| `job_chunks` | `job_id`, `job_version_id`, `chunk_type`, `source_url`, `created_at` |
| `profile_chunks` | `user_profile_id`, `resume_id`, `section`, `created_at` |
| `application_chunks` | `application_id`, `document_id`, `document_type`, `created_at` |

## Migration policy

- All schema changes must use Alembic.
- Use UTC timestamps.
- Use soft delete or status fields for user-owned data.
- Keep raw source content available for debugging and reprocessing.
