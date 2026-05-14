# Service APIs

This document defines the first API surface. Endpoints should be implemented incrementally.

## API principles

- Use `/api/v1` for product APIs.
- Use typed request and response schemas.
- Use cursor pagination for large lists.
- Return job IDs, profile IDs, and application IDs as UUID strings.
- Keep LLM workflow endpoints asynchronous when generation may take more than a few seconds.

## Health

```http
GET /health
```

Response:

```json
{"status": "ok"}
```

## Jobs

```http
GET /api/v1/jobs
GET /api/v1/jobs/{job_id}
POST /api/v1/jobs/import-url
POST /api/v1/jobs/sources/{source_id}/refresh
```

## User profile

```http
POST /api/v1/resumes
GET /api/v1/resumes/{resume_id}
POST /api/v1/profiles/extract
GET /api/v1/profiles/{profile_id}
PATCH /api/v1/profiles/{profile_id}
```

## Matching

```http
POST /api/v1/matching/label-sample
POST /api/v1/matching/train
POST /api/v1/matching/score
GET /api/v1/matching/profiles/{profile_id}/jobs
```

## Applications

```http
POST /api/v1/applications
GET /api/v1/applications
GET /api/v1/applications/{application_id}
PATCH /api/v1/applications/{application_id}
POST /api/v1/applications/{application_id}/generate
GET /api/v1/applications/{application_id}/documents
```

## Feedback

```http
POST /api/v1/feedback
```

Example payload:

```json
{
  "profile_id": "uuid",
  "job_id": "uuid",
  "event_type": "good_match",
  "notes": "Strong backend and ML systems fit."
}
```

## Internal worker commands

Worker tasks are not public APIs. They should be triggered through service methods or administrative API endpoints.
