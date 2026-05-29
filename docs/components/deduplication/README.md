# Deduplication

> **Status:** **MVP** implemented (2026-05-18). Tiered deterministic
> matcher (URL → strict fingerprint → loose fingerprint → fuzzy title)
> + async outbox → Celery → cluster persistence + recency-fill merged
> canonical record. See the spec for design details:
>
> | Iteration | Spec | Plan |
> |---|---|---|
> | M (MVP) | [`2026-05-18-deduplication-mvp-design.md`](../../superpowers/specs/2026-05-18-deduplication-mvp-design.md) | [`2026-05-18-deduplication-mvp.md`](../../superpowers/plans/2026-05-18-deduplication-mvp.md) |

## Role

Collapse cross-portal duplicate `jobs` rows produced by
[normalization](../normalization/README.md) into **clusters** and
expose a merged, query-ready canonical record per cluster. Downstream
consumers (search UI, matching, RAG indexing, labeling) read
`job_clusters` as the unit of truth — never the underlying `jobs`
table directly — so a 3-portal duplicate appears as one result and
costs one embedding instead of three.

## Boundary

```text
job_versions  (normalization output, existing)
  -> dedup_jobs (outbox, written in same tx as job_versions)
  -> Celery task: deduplicate_version
  -> DeduplicationService (apps/api/app/services/deduplication)
  -> TieredMatcher (4 SQLAlchemy-bound tiers in apps/api)
  -> RecencyFillStrategy (pure, in packages/deduplication)
  -> job_clusters / job_cluster_locations / job_cluster_languages
```

The pure `packages/deduplication` package is SQLAlchemy-free; it owns
Pydantic contracts, enums, the swappable `MergeStrategy` protocol with
the default `RecencyFillStrategy`, and the rapidfuzz title helper.
SQLAlchemy-bound matchers + service live in `apps/api`.

## Developer workflow

All three demo targets run inside the dev compose `api` container and
share the same Postgres + MinIO/S3 state, so the sequence below is the
documented end-to-end developer flow.

```bash
# 1. Scrape raw data into Postgres + MinIO via the api container.
make ingest-demo

# 2. Drain queued normalizer_jobs into canonical job rows and the
#    dedup_jobs outbox.
make normalize-demo

# 3. Drain pending dedup_jobs and assign each completed Job a cluster.
make dedup-demo

# 4. Inspect the per-portal histogram (host-side view of the artifact
#    written by the api container).
cat data/processed/deduplication/_summary.json | jq .

# 5. Pure-package tests
make test-deduplication
```

`make dedup-demo-reset` wipes all clusters and re-runs from scratch
against the same DB state. The chain itself is also covered by
`tests/integration/test_demo_flow_e2e.py`, which exercises the three
script callables in sequence against a throwaway database and a
`FakeHttpClient`.

## Tier order (spec §6.1)

| Tier | Reason | Lookup |
|---|---|---|
| 1 | `url` | `jobs.canonical_url` equality |
| 2 | `fingerprint_strict` | `job_versions.fingerprint_hash` equality on current versions |
| 3 | `fingerprint_loose` | `job_versions.fingerprint_loose` equality on current versions (drops salary) |
| 4 | `fuzzy_title` | `(jobs.company_id, primary_country)` block + rapidfuzz normalized Levenshtein similarity ≥ 90 on normalized `title` |
| — | `singleton` | No candidates; cluster of size 1 |

First match wins. A `Job` whose normalization failed is excluded from
clustering until a later successful re-normalization.

## Canonical record (spec §5.1)

`job_clusters` carries flat typed columns mirroring the display-relevant
subset of `job_versions` (title, salary_min/max, remote_policy,
posted_at, employment_type, …), so SQL filtering / ordering works
natively. Array-shaped fields (locations, languages, skills) live in
sibling tables `job_cluster_locations` / `job_cluster_languages` and
the `skills` column. The merge strategy used is stamped on
`job_clusters.merge_strategy`; the default is `recency-fill-v1`.

## Per-member apply links

The UI surfaces "Available on Lever, Remotive, WeWorkRemotely" by
joining `jobs.cluster_id` + `job_versions.is_current` +
`ingestion_portals`:

```sql
SELECT
  c.id AS cluster_id,
  c.title, c.salary_min, ...,
  json_agg(json_build_object(
    'portal_slug',   p.portal_id,
    'canonical_url', j.canonical_url,
    'apply_url',     jv.apply_url,
    'source_url',    jv.source_url,
    'first_seen_at', j.first_seen_at
  ) ORDER BY jv.normalized_at DESC) AS sources
FROM job_clusters c
JOIN jobs j ON j.cluster_id = c.id AND j.status = 'active'
JOIN job_versions jv
  ON jv.job_id = j.id AND jv.is_current AND jv.normalization_status = 'completed'
JOIN ingestion_portals p ON p.id = j.portal_uid
WHERE c.id = $1
GROUP BY c.id;
```

## Idempotency

- `dedup_jobs(job_version_id)` is UNIQUE. Re-enqueuing the same version
  resets the existing row to `pending`.
- The worker locks the outbox row with `SELECT … FOR UPDATE`; a
  duplicate Celery run no-ops if `status = done`.
- The cluster snapshot is recomputed deterministically from
  `(cluster_id, current versions of members)` — re-running is a
  fixed-point operation.

## Failure and retry contract

`DeduplicationService` is flush-only on both paths — it never commits.

On **success** the Celery wrapper commits the transaction.

On **failure** the wrapper rolls back the transaction (discarding any
partial cluster mutations), then records `FAILED` status and increments
`attempt_count` in a fresh session via `_mark_outbox_failed`. This
keeps partial writes out of the DB while preserving the failure audit
record.

Celery retries the task up to 3 times with exponential backoff. After
all retries are exhausted the row stays `FAILED`. An outbox sweeper
(deferred — spec §10) or manual reset can return it to `pending`.

Re-running normalization for an unchanged snapshot resets a `FAILED`
dedup row to `pending` and re-enqueues it, enabling recovery without
manual intervention.

## Deferred work (spec §10)

- Re-cluster on member update (membership is frozen at first dedup today).
- Semantic similarity tier (Phase 3 / RAG dependency).
- LLM tiebreaker for fuzzy near-misses (depends on llm-gateway).
- Outbox sweeper for broker-down recovery.
- Cluster split/merge admin tooling.

## Related

- [Normalization component](../normalization/README.md) — produces
  the `dedup_jobs` outbox this component drains.
- [Ingestion component](../ingestion/README.md) — upstream of
  normalization; defines the outbox→worker pattern this component reuses.
- [`docs/database-schema.md`](../../database-schema.md) — top-level
  relational schema.
- [`docs/components/matching/README.md`](../matching/README.md) — future
  downstream consumer; will key match scoring off `cluster_id`.
