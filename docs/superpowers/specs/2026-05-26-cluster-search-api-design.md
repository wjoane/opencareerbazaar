# Cluster Search API — Design Spec

**Date:** 2026-05-26
**Status:** Approved

## Overview

Expose the `job_clusters` data via two REST endpoints: a search/filter/sort/paginate surface and a full-detail lookup. No authentication for this iteration. Text search is deferred.

## Endpoints

All routes are mounted under `/api/v1`.

### `POST /api/v1/clusters/search`

Browse, filter, sort, and paginate cluster summaries.

### `GET /api/v1/clusters/{cluster_id}`

Return the full cluster record — all scalar fields, child locations, child languages, and member jobs with origin portal info.

## Request Schema — `POST /api/v1/clusters/search`

All fields are optional. Omitting the body returns all clusters with default sort and pagination.

```json
{
  "filters": {
    "employment_type": ["full_time", "contract"],
    "seniority": ["senior", "lead"],
    "remote_policy": ["remote", "hybrid"],
    "contract_term": ["permanent"],
    "visa_sponsorship": ["offered"],
    "education_min": "bachelor",
    "salary_min": 50000,
    "salary_max": 120000,
    "salary_currency": "EUR",
    "salary_period": "yearly",
    "country_iso2": ["BE", "FR"],
    "skills": ["python", "fastapi"]
  },
  "sort": {
    "field": "posted_at",
    "direction": "desc"
  },
  "page": {
    "limit": 20,
    "offset": 0
  }
}
```

### Filter semantics

| Filter | Type | Semantics |
|---|---|---|
| `employment_type` | `list[EmploymentType]` | OR — cluster matches any listed value |
| `seniority` | `list[Seniority]` | OR |
| `remote_policy` | `list[RemotePolicy]` | OR |
| `contract_term` | `list[ContractTerm]` | OR |
| `visa_sponsorship` | `list[VisaSponsorship]` | OR |
| `education_min` | `EducationLevel` | cluster's `education_min` ≥ given level (ordinal) |
| `salary_min` | `Decimal` | cluster's `salary_min` ≥ given value; only applied when `salary_currency` and `salary_period` also provided |
| `salary_max` | `Decimal` | cluster's `salary_max` ≤ given value; same currency/period guard |
| `salary_currency` | `str (ISO 4217)` | exact match on `salary_currency` |
| `salary_period` | `SalaryPeriod` | exact match on `salary_period` |
| `country_iso2` | `list[str]` | OR — cluster has at least one location row with a matching country |
| `skills` | `list[str]` | AND — cluster's skills array contains **all** listed values (case-insensitive) |

Filters are combined with AND across fields.

### Sort fields

| Field | Column |
|---|---|
| `posted_at` | `job_clusters.posted_at` |
| `member_count` | `job_clusters.member_count` |
| `salary_min` | `job_clusters.salary_min` |
| `created_at` | `job_clusters.created_at` |

Default: `created_at DESC`. `NULL` values sort last for ascending, first for descending.

### Pagination

`limit` default 20, max 100. `offset` default 0.

## Response Schema — `POST /api/v1/clusters/search`

```json
{
  "total": 142,
  "limit": 20,
  "offset": 0,
  "items": [
    {
      "id": "uuid",
      "title": "Senior Backend Engineer",
      "member_count": 3,
      "posted_at": "2026-05-01T00:00:00Z",
      "employment_type": "full_time",
      "seniority": "senior",
      "remote_policy": "remote",
      "salary_min": 80000,
      "salary_max": 110000,
      "salary_currency": "EUR",
      "salary_period": "yearly",
      "locations": [
        {"country_iso2": "BE", "city": "Brussels", "is_primary": true}
      ],
      "skills": ["python", "fastapi"]
    }
  ]
}
```

`items` contains cluster summaries. Description fields and full child arrays are omitted; they appear only in the detail response.

## Response Schema — `GET /api/v1/clusters/{cluster_id}`

Returns HTTP 404 if the cluster does not exist.

```json
{
  "id": "uuid",
  "title": "Senior Backend Engineer",
  "description_markdown": "...",
  "description_plain": "...",
  "posted_at": "2026-05-01T00:00:00Z",
  "valid_through": null,
  "language_of_listing": "en",
  "employment_type": "full_time",
  "contract_term": "permanent",
  "seniority": "senior",
  "category": null,
  "job_team": null,
  "job_department": "Engineering",
  "remote_policy": "remote",
  "work_from_anywhere": "unlimited",
  "wfa_days_per_year": null,
  "timezone_overlap_hours": null,
  "relocation_offered": null,
  "visa_sponsorship": "offered",
  "salary_min": 80000,
  "salary_max": 110000,
  "salary_currency": "EUR",
  "salary_period": "yearly",
  "salary_equity": null,
  "salary_commission": null,
  "experience_min_years": 3.0,
  "experience_max_years": 7.0,
  "education_min": "bachelor",
  "skills": ["python", "fastapi"],
  "member_count": 3,
  "match_reason": "strict_fingerprint",
  "merged_at": "2026-05-20T10:00:00Z",
  "created_at": "2026-05-15T08:00:00Z",
  "updated_at": "2026-05-20T10:00:00Z",
  "locations": [
    {
      "country_iso2": "BE",
      "region": "Brussels-Capital",
      "city": "Brussels",
      "raw_text": "Brussels, Belgium",
      "is_primary": true
    }
  ],
  "languages": [
    {
      "language_iso639_1": "en",
      "level": "c1",
      "requirement": "required",
      "raw_text": "English C1 required"
    }
  ],
  "members": [
    {
      "job_id": "uuid",
      "canonical_url": "https://jobs.example.com/job/123",
      "portal_id": "lever-palantir",
      "portal_name": "Palantir (Lever)"
    }
  ]
}
```

## Architecture

### New files

| Path | Purpose |
|---|---|
| `apps/api/app/routers/clusters.py` | FastAPI router with the two endpoints |
| `apps/api/app/schemas/clusters.py` | Pydantic request/response models |
| `apps/api/app/services/clusters/service.py` | `ClusterQueryService` — query logic |
| `apps/api/app/services/clusters/__init__.py` | Package init |
| `apps/api/tests/test_cluster_api.py` | Unit tests using SQLite in-memory DB |

### Changed files

| Path | Change |
|---|---|
| `apps/api/app/main.py` | Register clusters router |

### Service boundary

`ClusterQueryService` receives a SQLAlchemy `Session` and exposes two methods:

- `search(body: ClusterSearchRequest) -> ClusterSearchResponse` — builds a `SELECT` with dynamic `WHERE`, `ORDER BY`, and `LIMIT/OFFSET`; runs a parallel `COUNT(*)` for the `total` field.
- `get(cluster_id: UUID) -> ClusterDetailResponse | None` — loads the cluster with `selectinload` for locations, languages, and joined member jobs + their portals.

No Celery, no LLM calls, no external I/O.

### `education_min` ordinal filter

`EducationLevel` members are ordered: `none < high_school < associate < bachelor < master < phd`. The filter translates to a SQL `CASE` expression or an `IN` of all levels ≥ the requested level.

### `skills` AND filter

PostgreSQL: `skills @> ARRAY['python','fastapi']` (with `ilike` normalization applied at insert time — skills are already lowercase in the cluster). SQLite (tests): `json_each` with a subquery.

Since the cluster model uses `.with_variant(JSON, "sqlite")` for the skills array, the test fixture must insert skills as a JSON string on SQLite, and the service must use `func.cast` or a raw fragment that degrades gracefully.

### `country_iso2` filter

Implemented as an `EXISTS` subquery against `job_cluster_locations`:

```sql
EXISTS (
  SELECT 1 FROM job_cluster_locations
  WHERE cluster_id = job_clusters.id
  AND country_iso2 = ANY(:countries)
)
```

## Deferred

- Full-text search (title + description) — requires `tsvector` column or per-query `to_tsvector()`.
- Cursor-based pagination.
- Sorting by location or language fields.

## Testing strategy

Unit tests use SQLite in-memory via the existing conftest pattern. Fixtures seed a small set of clusters with varied fields to cover:

- Each filter type applied in isolation
- Multiple filters combined
- Sort by each supported field, both directions
- Pagination (limit/offset, total count)
- Detail endpoint: 200 with full payload, 404 for missing ID
- Member list includes correct portal name and URL
