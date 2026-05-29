# Cross-Portal Deduplication — MVP Design

**Date:** 2026-05-18
**Component:** `packages/deduplication` (new) + cluster schema additions in `apps/api/app/models/`
**Status:** Design approved; ready for implementation plan.
**Author:** brainstormed via superpowers:brainstorming
**Upstream:** Phase 2 of `docs/implementation-steps.md` ("Add basic deterministic deduplication"). The normalization component (`docs/components/normalization/README.md`) was built with this downstream consumer in mind: every `job_versions` row already carries a `fingerprint_hash`, and the README's "Related" section forward-links to this component.

---

## 1. Context

The normalization subsystem (M2 / M2.1 / M2.2, shipped 2026-05-16 through 2026-05-18) consumes the `normalizer_jobs` outbox written by ingestion and produces canonical relational records. Each portal listing becomes its own `Job` row keyed by `(portal_uid, external_id)`, with one `JobVersion` per content-hash change of the raw snapshot. Today, the same logical job posted on three portals (e.g., a Lever-hosted listing also surfaced via Remotive RSS and WeWorkRemotely) results in three independent `Job` rows the UI cannot reconcile.

This component groups duplicate `Job` rows into **clusters** and exposes a merged, query-ready canonical record per cluster that downstream consumers (search UI, matching, RAG indexing, labeling) treat as the unit of truth — collapsing N duplicate listings into one displayable result while preserving the per-portal apply links so users can navigate to any underlying source.

The seven portals currently scraping live data:

| Portal | Driver | Identity signal strength |
|---|---|---|
| ashby-demo | json_api | strong — `canonical_url`, structured location, multi-tier salary |
| lever-palantir | json_api | strong — `canonical_url`, structured location |
| realworkfromanywhere | html + ld+json | medium — derived `canonical_url`, JSON-LD title/company |
| workew | html + ld+json | medium |
| remotive | rss_feed | weak — RSS GUID, free-text location |
| weworkremotely | rss_feed | weak |
| actiris-brussels | html | medium — French-locale text fields |

This mix — three strong, two medium, two weak — is why a tiered matcher is needed: a single signal (e.g., URL only, or strict fingerprint only) under-recalls on the weak portals.

## 2. Objective

Transform the today-flat list of `Job` rows into a **clustered** representation that supports:

- **Single result per logical job** in the search UI, with all portal sources surfaced inline ("Available on Lever, Remotive, WeWorkRemotely").
- **Cluster-keyed downstream work**: future embedding / labeling / scoring components key off `cluster_id`, so a 3-portal duplicate costs one embedding, not three.
- **Determinism and explainability**: every cluster carries a `match_reason` recording which tier collapsed it; every merged canonical carries the `merge_strategy` name that produced it. No black-box similarity for MVP.
- **Idempotent reprocessing**: re-running the dedup worker on the same `job_versions` row is a fixed-point operation.

**Non-goals (deferred — see §10):**

- Semantic / embedding-based similarity (depends on Phase 3 RAG + Qdrant).
- LLM-assisted tiebreaker for ambiguous near-fuzzy matches (depends on the llm-gateway component).
- Re-clustering on member content change — membership is frozen at first dedup for the MVP.
- Cluster split/merge admin tooling.
- Cross-cluster supervised learning for threshold tuning.

## 3. Decisions Log

Made during the 2026-05-18 brainstorm:

| # | Decision | Rationale |
|---|---|---|
| 1 | Cluster model: `job_clusters` table + nullable `jobs.cluster_id` FK | Attaches cluster-level metadata (`match_reason`, `merge_strategy`), supports plain SQL joins. Edge-list and self-FK (union-find) alternatives were rejected for query ergonomics. |
| 2 | Eager singletons: every `Job` ends up in exactly one cluster (size ≥ 1) | Removes `cluster_id IS NULL` branching downstream; "the cluster row IS the canonical record" is the single mental model. |
| 3 | Merged canonical stored as **flat typed columns** on `job_clusters` (not JSONB) | User-directed; native SQL filters/orderings on `salary_min`, `remote_policy`, `posted_at`, `employment_type`, etc. The JSONB alternative was rejected because it would push every UI query through JSON operators. |
| 4 | Array-shaped fields (locations, languages) get sibling tables `job_cluster_locations` + `job_cluster_languages` | Mirrors the existing `job_locations` / `job_languages` shape so consumers learn one pattern. |
| 5 | Per-member apply links derived at query time | `jobs.cluster_id` + `job_versions.is_current` + `ingestion_portals` already carry everything the UI needs ("Available on X"). No new table. |
| 6 | Tiered deterministic matcher with 4 tiers in priority order: URL → strict fingerprint → loose fingerprint → fuzzy title | First three tiers are equality lookups on indexed columns (cheap). Fuzzy is rapidfuzz normalized Levenshtein similarity ≥ 90 inside a `(company_id, country_iso2)` block to keep candidate counts small. |
| 7 | New `fingerprint_loose` column on `job_versions` (title + company + country + city only — no salary) | Drops salary noise that breaks tier-2 across portals which disclose vs. omit pay. Emitted by normalization going forward; backfilled in the migration. |
| 8 | Async dedup via `dedup_jobs` outbox + Celery task `deduplicate_version` | Mirrors the ingestion→normalization handoff pattern; safe under retries; keeps dedup off the normalization hot path. |
| 9 | Membership frozen at first dedup; canonical snapshot **re-merged** on every member's new version | MVP cap. Stale clustering on title rewrites is documented; canonical fields stay fresh because the merger re-runs. Full re-cluster on update is deferred (§10). |
| 10 | Merge via swappable `MergeStrategy` protocol; default `RecencyFillStrategy` | "Most recently updated wins per field; older members fill the NULLs." Strategy name is stamped on `job_clusters.merge_strategy` so future algorithm changes are observable and per-cluster-backfillable. |
| 11 | Pure package + apps/api split (`packages/deduplication` + `apps/api/app/services/deduplication`) | Same layering as `packages/normalization`. Pure package owns Pydantic contracts, enums, merge strategies, and the fuzzy-title helper (all SQLAlchemy-free). `apps/api/app/services/deduplication` owns the SQLAlchemy-bound matchers, the `TieredMatcher` orchestrator, and the `DeduplicationService` persistence layer — matchers can't live in the pure package because they query the DB to find candidates. |
| 12 | Fuzzy block keys on `Job.company_id` (joined via the current version), not on a normalized string | Avoids re-deriving a fuzzy-comparable company string at query time; `company_id` is already canonicalized by the normalization service's `Company` upsert. |
| 13 | A `Job` whose normalization status is `failed` is **excluded** from clustering | Excluded from candidate lookups and from cluster membership. Its cluster_id stays NULL; once a later normalization succeeds, dedup picks it up. |

## 4. Entity Model

```mermaid
erDiagram
    ingestion_portals ||--o{ jobs : "scraped from"
    companies ||--o{ jobs : "employs"
    jobs ||--o{ job_versions : "(existing) versioned"
    jobs }o--|| job_clusters : "groups (N:1)"
    job_clusters ||--o{ job_cluster_locations : "merged locations"
    job_clusters ||--o{ job_cluster_languages : "merged languages"
    job_versions ||--o| dedup_jobs : "queues outbox"
```

Pipeline orientation:

```text
NormalizationService.persist_version()
   ├─ INSERT job_versions (existing)                              ──┐
   └─ INSERT dedup_jobs(job_version_id, status='pending')         ──┤  same Postgres tx
                                                                    │
                                  Celery worker drains the outbox  ─┘
                                                  │
                                                  ▼
              DeduplicationService.deduplicate_version(version_id)
                                                  │
        ┌─────────────────────────────────────────┼──────────────────────────────────────┐
        ▼                                         ▼                                       ▼
  TieredMatcher.find()                  set/assign cluster_id              refresh job_clusters + child rows
  (URL → fp_strict → fp_loose →         (frozen membership if              via MergeStrategy.merge(members)
   fuzzy block-by-company+country,       cluster_id already set,
   rapidfuzz normalized similarity ≥ 90 on title)   else create/join cluster)
```

## 5. Schema — Tables

All UUIDs default to `uuid4()`. All timestamps are `timestamptz` in UTC. Enums are native Postgres `CREATE TYPE ... AS ENUM` per [[feedback-postgres-enums]]; `NULL` means "unknown" per [[feedback-null-over-unspecified]].

### 5.1 `job_clusters`

The merged canonical record. One row per cluster. Display-relevant columns mirror `job_versions`; columns that are array-shaped move to sibling tables (§5.2 / §5.3).

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `match_reason` | `match_reason_enum` NOT NULL | Which tier produced the cluster (see §6.1). |
| `merge_strategy` | `text` NOT NULL | Name of the `MergeStrategy` that produced the current snapshot. |
| `fingerprint_strict` | `text` NULL | Representative strict fingerprint of the cluster's members; NULL if the cluster was formed by URL or fuzzy match across heterogeneous strict fingerprints. |
| `fingerprint_loose` | `text` NOT NULL | Representative loose fingerprint; stable across members of a tier-3 cluster. |
| `member_count` | `integer` NOT NULL DEFAULT 1 | Denormalized; maintained by the service. |
| `merged_at` | `timestamptz` NOT NULL | When the snapshot was last refreshed. |
| `created_at` | `timestamptz` NOT NULL | |
| `updated_at` | `timestamptz` NOT NULL | |
| — *merged display fields below this line; all sourced by MergeStrategy* — | | |
| `title` | `text` NOT NULL | |
| `description_markdown` | `text` NOT NULL | |
| `description_plain` | `text` NULL | |
| `posted_at` | `timestamptz` NULL | |
| `valid_through` | `timestamptz` NULL | |
| `language_of_listing` | `char(2)` NULL | |
| `employment_type` | `employment_type_enum` NULL | |
| `contract_term` | `contract_term_enum` NULL | |
| `seniority` | `seniority_enum` NULL | |
| `category` | `text` NULL | |
| `job_team` | `text` NULL | |
| `job_department` | `text` NULL | |
| `remote_policy` | `remote_policy_enum` NULL | |
| `work_from_anywhere` | `wfa_policy_enum` NULL | |
| `wfa_days_per_year` | `integer` NULL | |
| `timezone_overlap_hours` | `integer` NULL | |
| `relocation_offered` | `boolean` NULL | |
| `visa_sponsorship` | `visa_sponsorship_enum` NULL | |
| `salary_min` | `numeric(12,2)` NULL | |
| `salary_max` | `numeric(12,2)` NULL | |
| `salary_currency` | `char(3)` NULL | |
| `salary_period` | `salary_period_enum` NULL | |
| `salary_equity` | `boolean` NULL | |
| `salary_commission` | `boolean` NULL | |
| `experience_min_years` | `numeric(4,1)` NULL | |
| `experience_max_years` | `numeric(4,1)` NULL | |
| `education_min` | `education_level_enum` NULL | |
| `skills` | `text[]` NULL | Union across members, deduped case-insensitively. |

Reused enums (no new types): `employment_type_enum`, `contract_term_enum`, `seniority_enum`, `remote_policy_enum`, `wfa_policy_enum`, `visa_sponsorship_enum`, `salary_period_enum`, `education_level_enum`. All declared by migration `0002_canonical_schema`.

Check constraints (mirror `job_versions`):

```sql
CHECK (salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max)
CHECK (experience_min_years IS NULL OR experience_max_years IS NULL OR experience_min_years <= experience_max_years)
CHECK (wfa_days_per_year IS NULL OR wfa_days_per_year BETWEEN 0 AND 366)
CHECK (timezone_overlap_hours IS NULL OR timezone_overlap_hours BETWEEN 0 AND 24)
```

### 5.2 `job_cluster_locations`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `cluster_id` | `uuid` FK → `job_clusters(id)` ON DELETE CASCADE | |
| `country_iso2` | `char(2)` NULL | |
| `region` | `varchar(255)` NULL | |
| `city` | `varchar(255)` NULL | |
| `raw_text` | `text` NOT NULL | Most-recently-updated member's raw text wins; ties broken alphabetically (deterministic). |
| `is_primary` | `boolean` NOT NULL DEFAULT false | At most one primary per cluster (partial unique index, §7). |

Merge rule: distinct `(country_iso2, region, city)` triples across the cluster's members' current `job_locations`. `is_primary=true` is taken from the most-recently-updated member's primary location.

### 5.3 `job_cluster_languages`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `cluster_id` | `uuid` FK → `job_clusters(id)` ON DELETE CASCADE | |
| `language_iso639_1` | `char(2)` NOT NULL | |
| `level` | `cefr_level_enum` NULL | If multiple members specify a CEFR level for the same language, the **most restrictive** (highest) wins. |
| `requirement` | `language_requirement_enum` NOT NULL | If members disagree, the most restrictive (`required` > `preferred`) wins. |
| `skills_breakdown` | `jsonb` NULL | Most-recently-updated member's breakdown wins (no structural merge — too brittle). |
| `raw_text` | `text` NOT NULL | Most-recently-updated member's raw text. |

`UNIQUE(cluster_id, language_iso639_1)`.

### 5.4 `dedup_jobs` (outbox)

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `job_version_id` | `uuid` FK → `job_versions(id)` ON DELETE CASCADE | |
| `status` | `dedup_job_status_enum` NOT NULL | |
| `attempt_count` | `integer` NOT NULL DEFAULT 0 | |
| `last_error` | `text` NULL | |
| `enqueued_at` | `timestamptz` NOT NULL | |
| `processed_at` | `timestamptz` NULL | |

`UNIQUE(job_version_id)` — at most one outbox row per version. A re-enqueue resets `status='pending'` and clears `last_error`.

### 5.5 Changes to existing tables

**`jobs`** — adds the cluster pointer:

| Column | Type | Notes |
|---|---|---|
| `cluster_id` | `uuid` FK → `job_clusters(id)` ON DELETE SET NULL | NULL only transiently (pre-dedup or for `normalization_status='failed'` jobs). |
| `cluster_match_reason` | `match_reason_enum` NULL | Why **this** Job joined the cluster (not the cluster's overall reason — they can differ if the cluster was created by URL but a later member joined by fuzzy). |

**`job_versions`** — adds the loose fingerprint:

| Column | Type | Notes |
|---|---|---|
| `fingerprint_loose` | `text` NOT NULL DEFAULT '' | Backfilled in the migration by recomputing from current row values. Default dropped after backfill so future inserts must supply it. |

## 6. Enum Catalog

### 6.1 `match_reason_enum`

| Value | Tier | Meaning |
|---|---|---|
| `url` | 1 | Two jobs share a `canonical_url` (after URL normalization). |
| `fingerprint_strict` | 2 | Two jobs' current versions share `fingerprint_hash`. |
| `fingerprint_loose` | 3 | Two jobs' current versions share `fingerprint_loose`. |
| `fuzzy_title` | 4 | Two jobs share `(company_id, country_iso2)` AND rapidfuzz normalized Levenshtein similarity of their normalized titles ≥ 90. |

Title normalization for fuzzy comparison reuses the same `_norm()` helper as `packages/normalization/fingerprint.py` (lowercase, collapse whitespace, strip). `country_iso2` for blocking comes from the **primary** location of each job's current version (`job_locations WHERE is_primary AND version_id = current_version.id`); jobs whose current version has no primary location with a non-null `country_iso2` are not eligible for tier-4 matching.
| `singleton` | — | The cluster has exactly one member (eager singleton). |

### 6.2 `dedup_job_status_enum`

`pending` | `in_progress` | `done` | `failed`

## 7. Indexes

```sql
-- Tier-3 lookup on cluster side
CREATE INDEX ix_job_clusters_fp_loose ON job_clusters(fingerprint_loose);

-- Tier-3 lookup on version side (only currents matter)
CREATE INDEX ix_job_versions_fp_loose_current
  ON job_versions(fingerprint_loose) WHERE is_current;

-- Cluster join from jobs
CREATE INDEX ix_jobs_cluster_id ON jobs(cluster_id);

-- Worker queue scan
CREATE INDEX ix_dedup_jobs_status_enqueued ON dedup_jobs(status, enqueued_at);

-- One primary location per cluster
CREATE UNIQUE INDEX uq_cluster_locations_primary
  ON job_cluster_locations(cluster_id) WHERE is_primary = true;
```

Tier-1 (URL) reuses the existing `jobs(canonical_url)` access path; tier-2 (strict fp) reuses the existing `job_versions(fingerprint_hash) WHERE is_current` index already added by `0002_canonical_schema`.

## 8. Pipeline Contract & Idempotency

### 8.1 Outbox write

`NormalizationService.persist_version()` writes:

```python
session.add(JobVersion(...))                                 # existing
session.add(DedupJob(
    job_version_id=version.id,
    status=DedupJobStatus.PENDING,
    enqueued_at=now_utc(),
))                                                            # NEW — same tx
session.commit()
celery_app.send_task("deduplicate_version", args=[version.id])
```

The DB row is the source of truth; the Celery enqueue is a hint. If the broker is unavailable, a periodic `scripts/drain_dedup_outbox.py` (post-MVP — tracked in §10) can re-enqueue `pending` rows older than N minutes.

### 8.2 Worker contract

```python
def deduplicate_version(version_id: UUID) -> None:
    with session.begin():
        outbox = lock_outbox_row(version_id)           # SELECT … FOR UPDATE
        if outbox.status == DedupJobStatus.DONE:
            return                                    # idempotent no-op
        outbox.status = DedupJobStatus.IN_PROGRESS
        outbox.attempt_count += 1

        version = load_current_version(version_id)
        if version.normalization_status == NormalizationStatus.FAILED:
            outbox.status = DedupJobStatus.DONE        # skip; do not cluster
            return

        job = version.job
        if job.cluster_id is None:
            cluster, reason = TieredMatcher(session).find_or_create(version)
            job.cluster_id = cluster.id
            job.cluster_match_reason = reason
        else:
            cluster = load_cluster(job.cluster_id)     # frozen membership

        members = load_cluster_members(cluster.id)     # Job + current JobVersion + locations + languages
        merged = MergeStrategy.merge(members)
        write_cluster_snapshot(cluster, merged, strategy_name=MergeStrategy.name)
        cluster.member_count = len(members)
        cluster.merged_at = now_utc()

        outbox.status = DedupJobStatus.DONE
        outbox.processed_at = now_utc()
```

Retry semantics: on exception, the worker rolls back the main transaction (discarding any partial cluster mutations) and records `FAILED` status + incremented `attempt_count` in a separate fresh session via `_mark_outbox_failed`. Celery task-level retries (max 3, exponential backoff) re-attempt the version automatically. After all retries exhaust the row stays `FAILED`; an outbox sweeper (deferred — §10) or manual reset can return it to `pending`. Note: `DeduplicationService` is flush-only on both the success and failure paths — it never commits; only the Celery wrapper commits (success) or delegates failure persistence (error).

### 8.3 TieredMatcher contract

```python
class MatcherTier(Protocol):
    name: MatchReason                                  # one of the enum values
    def find_candidates(self, version: JobVersion, session: Session) -> list[Job]: ...

class TieredMatcher:
    tiers: list[MatcherTier]   # in priority order

    def find_or_create(self, version: JobVersion) -> tuple[JobCluster, MatchReason]:
        for tier in self.tiers:
            candidates = tier.find_candidates(version, self.session)
            candidates = [c for c in candidates if c.cluster_id is not None and c.id != version.job_id]
            if not candidates:
                continue
            cluster = self._pick_cluster(candidates)   # most-common cluster_id; ties → lowest UUID
            return cluster, tier.name
        return self._create_singleton(version), MatchReason.SINGLETON
```

Notes:

- A tier returns Jobs whose **current** version matches. Stale/historical versions are not consulted.
- `_pick_cluster` exists because a tier may match Jobs in different clusters (rare but possible, e.g., two pre-existing clusters that happen to share a loose fingerprint with the new arrival). We pick the cluster with the most matched members; on ties, the cluster with the lowest UUID (deterministic). Cluster **merging** is deferred (§10).
- A tier may return zero candidates even when matches exist if every candidate Job is in `normalization_status=failed`.

The four MVP tiers:

| Tier | Class | Lookup |
|---|---|---|
| 1 | `UrlMatcherTier` | `jobs.canonical_url = ?` (after applying the same URL normalizer ingestion uses). |
| 2 | `StrictFingerprintTier` | `job_versions.fingerprint_hash = ? AND is_current` → JOIN `jobs`. |
| 3 | `LooseFingerprintTier` | `job_versions.fingerprint_loose = ? AND is_current` → JOIN `jobs`. |
| 4 | `FuzzyTitleTier` | `jobs WHERE company_id = ? AND EXISTS (current version's primary location country_iso2 = ?)` → rapidfuzz filter on title in Python. |

### 8.4 MergeStrategy contract

```python
@dataclass
class ClusterMember:
    job: Job
    current_version: JobVersion
    locations: list[JobLocation]
    languages: list[JobLanguage]

@dataclass
class MergedCluster:
    canonical: ClusterCanonicalView           # Pydantic; one-to-one with job_clusters columns
    locations: list[ClusterLocationRow]
    languages: list[ClusterLanguageRow]

class MergeStrategy(Protocol):
    name: ClassVar[str]
    def merge(self, members: list[ClusterMember]) -> MergedCluster: ...
```

#### Default: `RecencyFillStrategy` (name = `"recency-fill-v1"`)

- **Scalar fields** (everything on `ClusterCanonicalView` except `skills`):
  - Walk members in descending `current_version.normalized_at`.
  - First non-NULL value wins.
  - If all members are NULL, the merged field is NULL.
  - `title` and `description_markdown` are non-nullable in the schema, so they fall back to the most-recently-updated member's value unconditionally.
- **`skills`** (text[]): union across members, deduped case-insensitively, preserving the order of first appearance (descending member recency).
- **Locations**: distinct `(country_iso2, region, city)` rows across all members. `is_primary=true` is set on the row corresponding to the most-recently-updated member's primary location; all others get `is_primary=false`. `raw_text` and other display fields come from the most-recent contributing member.
- **Languages**: union by `language_iso639_1`. For each language:
  - `level`: highest CEFR level among contributors (most restrictive). NULL only if all contributors had NULL.
  - `requirement`: most restrictive (`required` > `preferred`).
  - `skills_breakdown` and `raw_text`: most-recently-updated contributor's values.

Strategy class lives in `packages/deduplication/src/jobfitengine_deduplication/merge/recency_fill.py`. The protocol lives in `merge/base.py`. The service injects the active strategy via constructor argument; the chosen strategy's `name` is written to `job_clusters.merge_strategy`.

### 8.5 Idempotency invariants

- Re-running `deduplicate_version(v)` is a fixed point: if `outbox.status == done`, return. If the cluster_id is set, only the snapshot refresh runs (which is itself deterministic over a fixed member set).
- `dedup_jobs.job_version_id` is `UNIQUE`. Re-emitting an outbox for the same version updates the existing row to `pending` rather than inserting a duplicate.
- Membership frozen: once `jobs.cluster_id` is set, no MVP code path mutates it. (Future re-clustering is opt-in and tracked in §10.)
- `member_count`, `merged_at`, and the entire `job_clusters` row's display fields are recomputed deterministically from `(cluster_id, current versions of members)`. Any inconsistency is a bug.

### 8.6 What downstream sees

The UI / matching / RAG query against `job_clusters` as the canonical entity. Per-cluster apply links and source attribution are derived at query time:

```sql
SELECT
  c.id                        AS cluster_id,
  c.title, c.salary_min, c.remote_policy, ...,        -- merged display fields
  json_agg(json_build_object(
    'job_id',        j.id,
    'portal_id',     p.id,
    'portal_slug',   p.slug,             -- e.g. 'lever-palantir'
    'portal_name',   p.name,
    'canonical_url', j.canonical_url,
    'apply_url',     jv.apply_url,
    'source_url',    jv.source_url,
    'first_seen_at', j.first_seen_at,
    'normalized_at', jv.normalized_at
  ) ORDER BY jv.normalized_at DESC) AS sources
FROM job_clusters c
JOIN jobs j ON j.cluster_id = c.id AND j.status = 'active'
JOIN job_versions jv
  ON jv.job_id = j.id AND jv.is_current AND jv.normalization_status = 'completed'
JOIN ingestion_portals p ON p.id = j.portal_uid
WHERE c.id = $1
GROUP BY c.id;
```

This `sources` array is what the UI binds to "Available on [Lever, Remotive, WeWorkRemotely]" badges, each linking out to the respective `apply_url` or `source_url`.

## 9. Demo Script & Make Targets

Mirrors the M2 workflow (host Python, no Docker required beyond a running Postgres).

```bash
# Prerequisite: data already in DB
make ingest-demo     # (existing) populate raw_listing_snapshots + normalizer_jobs
make normalize-demo  # (existing) populate jobs + job_versions

# This component
make dedup-demo                 # cluster every Job; print histograms (match_reason, cluster size)
make dedup-demo-summary         # just the histograms; reads data/processed/deduplication/_summary.json
make test-deduplication         # packages/deduplication unit tests
make lint-deduplication         # ruff + pylint
```

`scripts/run_dedup_demo.py`:

- Iterates every Job whose current version is `completed` and whose `cluster_id` is NULL or whose outbox row is `pending`.
- Calls `DeduplicationService.deduplicate_version()` synchronously.
- Writes per-portal cluster-membership counts + a global histogram to `data/processed/deduplication/_summary.json`.
- Exits 0 if all rows clustered without error.

## 10. Deferred Work Register

Out of scope for MVP; tracked separately for future iterations:

- **Re-cluster on member update** — when a member's new JobVersion changes its loose fingerprint or fuzzy-title signal, currently the member stays in its original cluster. A future M-iteration will re-evaluate membership.
- **Semantic similarity tier** — adds a Tier 5 driven by embeddings + Qdrant ANN search. Depends on Phase 3 (RAG).
- **LLM tiebreaker** — for fuzzy near-misses (e.g., ratio 85–89), an LLM judge can decide. Depends on the llm-gateway component.
- **Outbox sweeper** — periodic re-enqueue of `pending` rows older than N minutes (handles broker-down scenarios beyond Celery's per-task retries).
- **Cluster merge / split** — admin tooling to fix mis-classifications (e.g., a fuzzy-tier merge that turned out to be wrong).
- **Cross-cluster supervised tuning** — labeled pairs from user feedback to retune the fuzzy threshold and block keys.
- **Cluster-keyed downstream work** — embedding and labeling components will key off `cluster_id` once they land. Out of scope here; nothing to do beyond exposing `cluster_id` (already part of the schema).

## 11. Risks & Open Questions

- **Risk — fuzzy threshold tuning on a small fixture.** normalized Levenshtein similarity ≥ 90 is still a heuristic; we have only 7 portals and few engineered duplicates to validate it. **Mitigation:** the dedup-demo writes a `match_reason` histogram, and the integration test asserts at least one engineered cross-portal duplicate hits the fuzzy tier so a future tuning iteration has a baseline.
- **Risk — frozen membership stales clustering on listing rewrites.** A listing whose title is significantly rewritten will stay clustered with its now-different siblings. **Mitigation:** §10's "re-cluster on member update" is the eventual fix; for MVP the `merge_strategy` stamp makes re-runs cheap when that lands.
- **Risk — cluster-collision in Tier 4.** A fuzzy match could return Jobs across two pre-existing clusters. **Mitigation:** §8.3 specifies tie-breaking (largest matched-member cluster wins; ties → lowest UUID). Cluster merging itself is deferred.
- **Open — does `company_id` always exist when the FuzzyTitleTier runs?** Yes — the normalization service's `Company` upsert is part of `persist_version()` and runs before the outbox is written. The block key is therefore always resolvable.
- **Open — should `Job.is_canonical` exist as a column for downstream filters?** No — the cluster row IS the canonical record. Downstream queries join `job_clusters` directly. Member Jobs are only consulted to derive the `sources` array (§8.6).
- **Open — does the schema need a `job_clusters.canonical_url`?** No — there is no single canonical URL (the cluster has N). The sources array is the answer; UI picks any one as the default "view on portal" link, or shows all.

## 12. Implementation Sequence (preview)

Rough milestone breakdown. The detailed step-by-step TDD plan follows this spec via `superpowers:writing-plans`.

| Step | What |
|---|---|
| M0 | This design spec (committed before plan) |
| M1 | `packages/deduplication` skeleton + pyproject + smoke test |
| M2 | Pydantic contracts: `ClusterCanonicalView`, `ClusterLocationRow`, `ClusterLanguageRow`, `ClusterMember`, `MergedCluster`, `MatchReason` enum, `DedupJobStatus` enum |
| M3 | `compute_loose_fingerprint()` in `packages/normalization/fingerprint.py` + wire into `NormalizationPipeline` so every new `JobVersion` carries it |
| M4 | SQLAlchemy models: `JobCluster`, `JobClusterLocation`, `JobClusterLanguage`, `DedupJob` + `cluster_id` / `cluster_match_reason` on `Job` + `fingerprint_loose` on `JobVersion` |
| M5 | Alembic migration `0003_dedup_schema`: enums, tables, FK additions, backfill of `fingerprint_loose` for existing rows |
| M6 | `MatcherTier` protocol + four tier implementations (URL, strict fp, loose fp, fuzzy title) |
| M7 | `TieredMatcher` orchestrator with tie-breaking |
| M8 | `MergeStrategy` protocol + `RecencyFillStrategy` default implementation |
| M9 | `DeduplicationService` (SQLAlchemy persistence — cluster create/join, snapshot refresh, child-row write) |
| M10 | Celery task `deduplicate_version` + outbox writer hook in `NormalizationService.persist_version()` |
| M11 | Per-fixture cluster tests against the 7 portal fixtures, including engineered cross-portal duplicates that exercise each of the four tiers at least once |
| M12 | `scripts/run_dedup_demo.py` + Makefile targets (`dedup-demo`, `test-deduplication`, `lint-deduplication`) |
| M13 | End-to-end integration test (`tests/integration/test_dedup_e2e.py`) against Postgres + Celery |
| M14 | `docs/components/deduplication/README.md` rewrite + `docs/database-schema.md` extension + cross-links from normalization README |

## 13. Definition of Done

- Alembic migration `0003_dedup_schema` applies cleanly forward and backward on Postgres and SQLite.
- `fingerprint_loose` is present on every `JobVersion` (new ones via the pipeline, existing ones via migration backfill).
- Each of the four matcher tiers is exercised by at least one parametrized test against engineered fixtures.
- `RecencyFillStrategy` is property-tested: order-independence (different member orderings produce the same merged cluster) and idempotency (re-merging the same members is a no-op).
- `DeduplicationService.deduplicate_version()` is idempotent on a fixed-point version_id (verified by re-running the same call).
- `make dedup-demo` exits 0 after `make normalize-demo` against the 7 fixture portals.
- `make test-deduplication` and `make lint-deduplication` pass.
- `docs/components/deduplication/README.md` reflects the implementation (replacing the current placeholder text).
- No unit test contacts a real LLM provider or a real Qdrant instance.
- Public configuration changes (if any — none expected for MVP) are reflected in `config/portals.example.yml` and `.env-example`.

## Related

- [[project-extraction-normalization-mvp]] — upstream component this consumes.
- [[feedback-postgres-enums]] — Postgres native ENUM types for `match_reason_enum` and `dedup_job_status_enum`.
- [[feedback-null-over-unspecified]] — NULL means unknown across the merged canonical record.
- `docs/components/normalization/README.md` — defines `fingerprint_hash` (extended here by `fingerprint_loose`).
- `docs/components/ingestion/README.md` — upstream outbox pattern this component mirrors.
- `docs/implementation-steps.md` — Phase 2 ("basic deterministic deduplication") closed by this component.
