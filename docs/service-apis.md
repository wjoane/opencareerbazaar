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

## Internal worker commands

Worker tasks are not public APIs. They should be triggered through service methods or administrative API endpoints.

Implemented Celery tasks:

- `dispatch_due_portal_scans`
- `run_portal_full_scan(portal_id)`
- `run_portal_incremental_scan(portal_id)`
- `rescrape_listing(listing_ref_id, portal_id)`
- `normalize_listing(normalizer_job_id)`

The deduplication service and `dedup_jobs` table exist, but no Celery dedup task or public administrative route is registered yet.

## Planned API groups

Jobs, resume/profile, matching, application, and feedback endpoints are planned but not implemented. See [`future-plans.md#planned-api-groups`](future-plans.md#planned-api-groups) for the roadmap endpoint list.
