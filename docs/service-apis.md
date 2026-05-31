# Service APIs

Status: Partially implemented.

This document lists the API surface that exists today. Planned endpoint groups live in [`future-plans.md`](future-plans.md) so readers do not mistake roadmap material for available routes.

## API principles

- Use `/api/v1` for product APIs.
- Use typed request and response schemas.
- Use cursor pagination for large lists.
- Return job IDs, profile IDs, and application IDs as UUID strings.
- Keep LLM workflow endpoints asynchronous when generation may take more than a few seconds.

## Health

Implemented.

```http
GET /health
```

Response:

```json
{"status": "ok"}
```

## Cluster search

Implemented.

```http
POST /api/v1/clusters/search
```

Request body (`ClusterSearchRequest`):

```json
{
  "filters": {
    "q": "string",
    "remote_policy": ["remote", "hybrid"],
    "employment_type": ["full_time"],
    "portal_ids": ["lever-palantir"],
    "skills_include": ["python"],
    "skills_exclude": ["java"],
    "exclude_unknown": ["remote_policy"]
  },
  "sort": { "field": "posted_at", "direction": "desc" },
  "page": 1,
  "page_size": 20
}
```

Returns a paginated `ClusterSearchResponse` with cluster rows and portal source links.

## Cluster detail

Implemented.

```http
GET /api/v1/clusters/{cluster_id}
```

Returns a `ClusterDetailResponse` with the full cluster record and all member job links (one per portal the role appears on).

## Internal worker commands

Worker tasks are not public APIs. They should be triggered through service methods or administrative API endpoints.

Implemented Celery tasks (M7 decoupled architecture):

- `dispatch_due_portal_scans` — beat tick: enqueues discovery tasks for due portals
- `run_portal_full_discovery(portal_id)` — paginate portal, upsert refs, enqueue scrape jobs (full)
- `run_portal_incremental_discovery(portal_id)` — same as above, incremental mode
- `dispatch_due_scrape_jobs` — beat tick: lease eligible scrape_jobs, route to scrape_listing
- `scrape_listing(scrape_job_id)` — process one leased scrape_jobs row
- `normalize_listing(normalizer_job_id)`
- `deduplicate_version(job_version_id)`

## Planned API groups

Resume/profile, matching, application, and feedback endpoints are planned but not implemented. See [`future-plans.md#planned-api-groups`](future-plans.md#planned-api-groups) for the roadmap endpoint list.
