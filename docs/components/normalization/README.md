# Job normalization

> **Status:**
> - **M2 (MVP):** implemented — package, canonical schema, persistence service,
>   Celery task, and demo script wired up and exercised against the seven
>   portal fixtures under `data/raw/ingestion/`.
> - **M2.1 (recursive & iterative extraction):** implemented.
>   Adds `extracted.<field>` path syntax, blank-aware iterative fall-through with
>   per-attempt provenance, and an `html_to_text` extractor.
> - **M2.2 (fuzzy enum matching):** implemented.
>   The inline `mapping:` table is a flat `source → canonical` set; the matcher
>   is shared by the `enum_mapping` strategy and the pipeline's post-extraction
>   canonicalization step. Fuzziness is **global** (M10) — the edit budget and
>   gate come from `FUZZY_ENUM_MAX_DIST` / `FUZZY_MIN_LENGTH` in `.env`; there
>   are no per-field or per-key `fuzzy:` knobs.
> - **M11 (LLM extractor + full field wiring):** implemented.
>   `extractors/llm.py` renders a versioned prompt from `jobfitengine_ai`, resolves its
>   `input_vars` from earlier-extracted fields, and calls `CompletionClient.complete_text`
>   via `jobfitengine_llm_gateway`. The gateway is injected as an optional dependency;
>   when unconfigured the strategy returns `found=False` and the pipeline falls through.
>   `normalizers/coerce.py` adds a declarative `CANONICAL_FIELD_COERCERS` registry so any
>   extractor strategy can fill any canonical field.
>
> Specs and plans:
>
> | Iteration | Spec | Plan |
> |---|---|---|
> | M2 (MVP) | [`2026-05-16-extraction-normalization-mvp-design.md`](../../superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md) | [`2026-05-16-extraction-normalization-mvp.md`](../../superpowers/plans/2026-05-16-extraction-normalization-mvp.md) |
> | M2.1 (recursive & iterative) | [`2026-05-17-recursive-iterative-extraction-design.md`](../../superpowers/specs/2026-05-17-recursive-iterative-extraction-design.md) | [`2026-05-17-recursive-iterative-extraction.md`](../../superpowers/plans/2026-05-17-recursive-iterative-extraction.md) |
> | M2.2 (per-rule fuzzy enum matching) | [`2026-05-18-fuzzy-enum-matching-design.md`](../../superpowers/specs/2026-05-18-fuzzy-enum-matching-design.md) | [`2026-05-18-fuzzy-enum-matching.md`](../../superpowers/plans/2026-05-18-fuzzy-enum-matching.md) |
> | M11 (LLM extractor) | [`2026-06-05-llm-extractor-design.md`](../../superpowers/specs/2026-06-05-llm-extractor-design.md) | [`2026-06-05-llm-extractor.md`](../../superpowers/plans/2026-06-05-llm-extractor.md) |

## Developer workflow

```bash
# Scrape raw data through the dev compose stack (Postgres + MinIO backed,
# enqueues normalizer_jobs rows). Runs inside the api container.
make ingest-demo

# Drain every queued normalizer_jobs row, persist canonical job_versions
# and dedup_jobs outbox rows in Postgres. Also runs inside the api container.
make normalize-demo

# Inspect the per-portal summary written into the host's ./data/processed
# tree by the api container.
cat data/processed/normalization/_summary.json | jq .

# Tests (host-only, no Docker, no Postgres)
make test-normalization
```

The Postgres-backed demo is the documented end-to-end path. A
filesystem-only variant — `make normalize-files-demo` — remains for
iterating on portal configs without spinning up Docker; it reads from
`data/raw/ingestion/` (populated by `make ingest-files-demo`) and writes
per-listing JSON files under `data/processed/normalization/` without
touching Postgres.

## Runtime dependency

The API and Celery worker import `jobfitengine_normalization` directly
(canonical ORM models reference its enums; the worker invokes the
pipeline). The package is installed editable inside
`apps/api/Dockerfile`:

```dockerfile
pip install -e /packages/ingestion[s3,playwright]
pip install -e /packages/normalization
```

Ingestion must be installed first because the normalization package
declares `jobfitengine-ingestion` as a regular dependency.

## Idempotency & versioning

- `(job_id, content_hash)` is UNIQUE on `job_versions`. Re-running the same `normalizer_jobs` row is a no-op.
- `is_current=true` is enforced on at most one version per job (partial unique index).
- Bumping `NORMALIZER_VERSION` and re-queuing all `normalizer_jobs` produces a new version row per snapshot *only if the output changes*.

## Deferred work

- Taxonomy canonicalization for `category` / `skills` / `team` / `department`: tracked separately.
- Postgres FTS / `tsvector` for non-RAG keyword search: tracked separately.

## Role

Consume raw scraped envelopes produced by [ingestion](../ingestion/README.md) and emit canonical, query-ready job records into Postgres. Deterministic-first: JSON path → HTML → regex → enum mapping → heuristic, with optional LLM enrichment via a versioned prompt and the completion gateway.

This component is the downstream consumer of the `normalizer_jobs` outbox written by the ingestion subsystem. It produces the relational records every other downstream component (matching, dedup, RAG indexing, UI search) reads from.

## Boundary

```text
raw_listing_snapshots (ingestion)
  -> normalizer_jobs (outbox)
  -> NormalizationPipeline           (packages/normalization, SQLAlchemy-free)
  -> NormalizedJobVersion (Pydantic)
  -> NormalizationService            (apps/api/app/services/normalization, SQLAlchemy)
  -> companies / jobs / job_versions / job_locations / job_languages
  -> dedup_jobs (outbox)             (dedup then queues the cluster-keyed
                                      enhancer_jobs for the M21 LLM gap-fill)
```

The package-level orchestrator (`NormalizationPipeline`) is SQLAlchemy-free. Persistence is the API layer's responsibility, mirroring the iteration-10 split established by ingestion.

### Outbox drain safety net

Each hop is enqueued onto Celery by the previous stage (`.delay`). A lost enqueue
(broker hiccup) or a dead worker can strand a row in a non-terminal state with no
in-flight task. The beat-scheduled `app.workers.outbox_tasks.drain_stalled_outboxes`
task is the recovery path: every `OUTBOX_DRAIN_INTERVAL_SECONDS` it re-enqueues
`normalizer_jobs` / `dedup_jobs` / `enhancer_jobs` rows whose last state change is
older than `OUTBOX_STALE_AFTER_SECONDS`. FAILED rows are redriven only while under
`OUTBOX_DRAIN_MAX_ATTEMPTS` so a poison message stops looping. The staleness window
keeps it from racing healthy in-flight work, and the downstream tasks are
idempotent, so a duplicate dispatch is harmless. Note this also serves as the
automatic dispatcher for `normalizer_jobs` (which otherwise have no production
producer of `normalize_listing` tasks outside the demo script).

## Per-portal configuration

The pipeline is configured per portal via a new `normalization:` block sibling to the existing `scraping:` block, inside each portal entry of `config/portals.example.yml`. Sketch:

```yaml
portals:
  - id: lever-palantir
    name: Lever - Palantir
    base_url: https://jobs.lever.co
    default_driver: json_api
    scraping:   # existing — owned by ingestion
      driver: json_api
      fields: { ... }
    normalization:                              # new — this component
      fields:
        title:           [{strategy: jsonpath, path: raw.title}]
        company_name:    [{strategy: jsonpath, path: raw.company}]
        description_html:[{strategy: jsonpath, path: raw.description_html}]
        posted_at:       [{strategy: jsonpath, path: raw.posted_at}]
        primary_location:[{strategy: jsonpath, path: raw.location}]
        employment_type:
          - strategy: enum_mapping
            path: raw.commitment
            mapping:
              Full-time: full_time
              Part-time: part_time
```

Each entry in `fields` is an ordered fallback list — the pipeline tries strategies in order and stops on the first that returns a value (spec §8). Fuzzy enum matching is on by default (rapidfuzz Levenshtein distance, `FUZZY_ENUM_MAX_DIST=1` / `FUZZY_MIN_LENGTH=5`), configured globally via env vars — there are no per-field or per-key knobs. See the [M2.2 spec](../../superpowers/specs/2026-05-18-fuzzy-enum-matching-design.md) for the matcher and [`.env-example`](../../../.env-example) for the knobs.

### Inline enum mappings

Enum tables are declared **inline** on the strategy that produces the field, via a
`mapping:` key — there is no separate top-level `enum_mappings:` block (supplying one
is a load-time error). The simplest form is a flat `source → canonical` table, an
exact-match table that is also matched fuzzily under the global defaults:

```yaml
fields:
  employment_type:
    - strategy: enum_mapping
      path: raw.employment_type
      mapping:
        FULL_TIME:  full_time
        PART_TIME:  part_time
        CONTRACTOR: contract
        Permanent:  full_time
```

Fuzziness is global (env vars `FUZZY_ENUM_MAX_DIST` / `FUZZY_MIN_LENGTH`); a
`fuzzy:` block inside `mapping:` is no longer accepted and fails validation.

`mapping:` may sit on any strategy, not just `enum_mapping`. On a `regex`/`jsonpath`
strategy the table is applied as post-extraction canonicalization — the strategy
extracts a raw string and the matcher maps it to the canonical value. The loader
rejects two inline `mapping:` tables on one field (a field has exactly one matcher)
and an `enum_mapping` strategy with no inline `mapping:` table. See
[`config/portals-yml-reference.md`](../../../config/portals-yml-reference.md#mapping)
for the full schema.

## Extractor strategies

| Strategy | Use case | When to reach for it |
|---|---|---|
| `jsonpath` | Structured fields in `json_api` and `rss_feed` envelopes | First choice; deterministic and fast |
| `html_to_markdown` | Sanitized HTML → markdown description | Description bodies |
| `html_to_text` | Sanitized HTML → collapsed plain text | When the canonical column is `description_plain` and the portal exposes only HTML |
| `regex` | Embedded values in free text | Salary in body text, IDs, locale dates |
| `css_selector` | Specific DOM fragments in HTML blobs | Tables, sibling-of-label patterns |
| `enum_mapping` | Map portal-specific strings to canonical enums (per-rule fuzzy distance, see [M2.2 spec](../../superpowers/specs/2026-05-18-fuzzy-enum-matching-design.md)) | `employment_type`, `remote_policy`, `contract_term` |
| `literal` | Always returns the configured value | "this portal is always full-time" |
| `heuristic` | First email, first external URL, etc. | Last-mile deterministic rules |
| `llm` | Free-text → structured via a versioned prompt + completion gateway | When deterministic strategies cannot extract a field; gateway must be configured in `.env` |

LLM extraction stays a stub for MVP — the spec explicitly defers it (§4.6 of the spec).

## Recursive extraction (`extracted.*` paths)

Any strategy that accepts a `path:` argument can read from a previously
extracted field by prefixing the path with `extracted.`. Fields are
extracted in the order they appear under `fields:` in the YAML — author
responsibility to place derived fields after their sources.

````yaml
fields:
  description_html:
    - {strategy: jsonpath, path: raw.description}

  description_plain:
    - {strategy: jsonpath, path: raw.description_plain}              # if portal has it
    - {strategy: html_to_text, path: extracted.description_html}     # else derive

  salary_min_raw:
    - {strategy: regex, path: extracted.description_plain,
       pattern: 'salary[:\s]+\$?([0-9,]+)'}
````

A reference to `extracted.X` for an undeclared or failed-upstream field
resolves to `None`; the dependent strategy is counted as a miss or
error, and the iterative loop falls through to the next configured
strategy.

## Iterative fallback semantics

Each entry in `fields[<name>]` is tried in declaration order. The loop
stops on the first **ok** outcome; **miss**, **blank**, and **error**
all fall through.

| Outcome | Trigger |
|---|---|
| `ok` | Strategy returned `found=True` and the value is not blank |
| `miss` | Strategy returned `found=False`, no error |
| `blank` | Strategy returned `found=True` but value is `None`, whitespace-only string, or empty list/dict/set |
| `error` | Strategy returned `error` and `found=False` |

Numeric zero and `False` are **not** blank — they remain valid extracted
values for fields like `salary_min` or `relocation_offered`.

Every attempted strategy is recorded in
`extraction_metadata.<field>.attempts`, ending with the winning attempt:

````json
{
  "strategy": "regex",
  "source_path": "regex:salary[:\\s]+\\$?([0-9,]+) on extracted.description_plain",
  "attempts": [
    {"strategy": "regex", "source_path": "...", "outcome": "miss",  "error": null},
    {"strategy": "regex", "source_path": "...", "outcome": "ok",    "error": null}
  ]
}
````

## Normalizers

| Normalizer | Handles |
|---|---|
| `date` | ISO 8601, RFC 2822 (RSS pubDate), epoch milliseconds (Lever), bare ISO dates, and French-locale dates ("Créé le 16 mai 2026" — Actiris) |
| `salary` | Ashby `compensation.compensationTiers[]` multi-currency tiers, plus regex-extracted hourly wages (e.g. Actiris "€18,68/u") |
| `boolean` | `true`/`yes`/`1`/`enabled`/`offered` → True; `false`/`no`/`0`/`disabled`/`not_offered` → False; unrecognized → None |
| `location` | "Anywhere in the World", "City, ST" (US heuristic), multi-country strings (Remotive), "Remote - US", and postal-prefixed forms ("9000 - Gand", Actiris) — produces `NormalizedLocation` rows with `country_iso2`, `region`, `city` |
| `language` | Parses Actiris CEFR breakdowns into per-skill ratings (`{understand,write,read,speak}` × CEFR level) with overall level = `min(skill levels)` |

## Canonical schema (additions)

The migration adds five tables and 14 native ENUM types. Highlights:

```text
companies
└─ jobs   (1:1 with source_listing_refs from ingestion)
   └─ job_versions   (one per content-hash change of the raw snapshot)
      ├─ job_locations
      └─ job_languages
```

Key columns on `job_versions`:

| Group | Columns |
|---|---|
| Identity & lineage | `job_id`, `raw_snapshot_uid`, `normalizer_job_uid`, `content_hash`, `is_current`, `normalization_status`, `normalizer_version` |
| Display | `title`, `description_markdown`, `description_plain`, `apply_url`, `posted_at`, `valid_through`, `source_url`, `language_of_listing` |
| Employment shape | `employment_type`, `contract_term`, `seniority`, `category`, `job_team`, `job_department` |
| Location flexibility | `remote_policy`, `work_from_anywhere`, `wfa_days_per_year`, `timezone_overlap_hours`, `relocation_offered`, `visa_sponsorship` |
| Compensation | `salary_min`, `salary_max`, `salary_currency`, `salary_period`, `salary_equity`, `salary_commission`, `salary_tiers_raw` (jsonb) |
| Experience & skills | `experience_min_years`, `experience_max_years`, `education_min`, `skills_raw`, `skills` (text[]) |
| Provenance & errors | `extraction_metadata` (jsonb), `extraction_errors` (jsonb), `partial`, `fingerprint_hash` |

Two conventions, documented as project-wide design rules:

- **Postgres native ENUM types** (`CREATE TYPE ... AS ENUM`) over TEXT+CHECK. Pydantic `StrEnum` is the single source of truth, imported by both Alembic migrations and SQLAlchemy models.
- **NULL means unknown / missing — no `unspecified` enum sentinels.** `NULL` carries SQL's well-defined "unknown" semantics and lets queries distinguish "we didn't try" from "we tried and got no signal" using `extraction_errors`.

Full DDL with constraints + indexes is in the design spec; the SQLAlchemy column-by-column catalog is in the implementation plan (Tasks 4–5).

## Idempotency & versioning

- `(job_id, content_hash)` is `UNIQUE` on `job_versions`. Re-running the same `normalizer_jobs` row is a no-op.
- `is_current = true` is enforced on at most one version per job via a partial unique index.
- `companies` and `jobs` are upserted; child rows (`job_locations`, `job_languages`) are wiped-and-rewritten per version (cheaper than diffing, FK'd to the version not the job, so history is preserved).
- Per-field extraction failures append to `extraction_errors`, set `partial = true`, and the version still inserts (spec §10).
- Pipeline-level failures still write a `job_versions` row with `normalization_status = 'failed'` for audit; downstream consumers filter on `is_current AND normalization_status = 'completed'`.
- Bumping the `NORMALIZER_VERSION` constant and re-queuing all `normalizer_jobs` produces a new version row per snapshot **only if the output changes** — the `(job_id, content_hash)` uniqueness gate makes output-stable reprocessing a no-op.

## Provenance (`extraction_metadata`)

Every successfully extracted field gets a JSONB entry on the version row, shape per spec §9:

```json
{
  "salary_min": {
    "raw_value": "€18,68/u",
    "normalized_value": 18.68,
    "strategy": "regex",
    "source_path": "regex:€\\s*([\\d.,]+)\\s*/\\s*u on raw.body_text",
    "validation_status": "valid",
    "processed_at": "2026-05-16T13:25:14Z"
  }
}
```

A `_meta.normalizer_version` key carries the pipeline version that produced the row, redundant with the column for cheap filter queries ("re-normalize everything older than v1.2") while keeping the JSONB blob self-contained.

A GIN index on `extraction_metadata jsonb_path_ops` powers quality analytics like "which fields fall back to regex most often" without scanning the table.

## Developer workflow

```bash
# 1. Scrape raw data into Postgres + MinIO via the api container
make ingest-demo

# 2. Drain queued normalizer_jobs into canonical rows + dedup_jobs outbox
make normalize-demo

# 3. Inspect per-portal summary (counts + portal histogram)
cat data/processed/normalization/_summary.json | jq .

# 4. Tests (no DB, no Docker)
make test-normalization

# 5. End-to-end against the live stack
NORMALIZATION_INTEGRATION_TEST=1 make test-integration
```

`make normalize-demo` and `make ingest-demo` both run inside the api
container against the dev compose stack's Postgres + MinIO services and
write only a summary JSON under `data/processed/<stage>/`. The
filesystem-only `make ingest-files-demo` and `make normalize-files-demo`
variants are still available for iterating on a portal config without
spinning up Docker; they produce parallel directory trees under
`data/raw/ingestion/` and `data/processed/normalization/` so the
per-listing inputs and outputs can be diffed.

## Implementation history

The 25-task implementation plan is committed at [`docs/superpowers/plans/2026-05-16-extraction-normalization-mvp.md`](../../superpowers/plans/2026-05-16-extraction-normalization-mvp.md). Milestone roll-up:

| Step | What                                                                                              | Status |
|------|---------------------------------------------------------------------------------------------------|--------|
| M0   | Design spec + 25-task implementation plan committed (2026-05-16)                                  | done   |
| M1   | `packages/normalization` package scaffold + pyproject + smoke test                                | done   |
| M2   | Enum catalog (`StrEnum` mirror of every Postgres enum, single source of truth)                    | done   |
| M3   | Pydantic contracts: `NormalizedJobVersion`, `NormalizedCompany`, `NormalizedLocation`, `NormalizedLanguage`, `ExtractionError` | done   |
| M4   | SQLAlchemy 2 canonical models (companies / jobs / job_versions / job_locations / job_languages)   | done   |
| M5   | Alembic migration `0002_canonical_schema`: extensions + native enums + tables + partial indexes   | done   |
| M6   | `FieldMappingConfig` Pydantic + per-portal config loader                                          | done   |
| M7   | Extractor base protocol + `ExtractionResult` value type                                           | done   |
| M8   | `jsonpath` extractor (delegates to ingestion's restricted dot-path)                               | done   |
| M9   | `regex` + `literal` + `heuristic` extractors + `llm` stub                                         | done   |
| M10  | `html_to_markdown` + `css_selector` extractors                                                    | done   |
| M11  | `enum_mapping` extractor with rapidfuzz fallback                                                   | done   |
| M12  | Transformers (`string_cleanup`, `url_normalize`) + `fingerprint` helper                            | done   |
| M13  | Date normalizer (ISO / RFC 2822 / epoch-ms / FR locale)                                            | done   |
| M14  | Salary normalizer (Ashby multi-tier + regex extraction)                                            | done   |
| M15  | Boolean / location / language normalizers                                                          | done   |
| M16  | Format + range validators                                                                          | done   |
| M17  | Per-portal field-mapping YAML for the seven demo portals                                           | done   |
| M18  | `NormalizationPipeline` orchestrator (extract → transform → normalize → validate → assemble)       | done   |
| M19  | Per-portal fixture pipeline tests (parametrized over the 7 portals)                                | done   |
| M20  | `NormalizationService` (SQLAlchemy persistence layer with upserts + `is_current` flip)             | done   |
| M21  | Celery task wrapper (`normalize_listing`) + worker registration                                    | done   |
| M22  | `scripts/run_normalization_demo.py` filesystem demo script (now `make normalize-files-demo`)        | done   |
| M23  | Makefile targets (`normalize-demo`, `ingest-demo`, `test-normalization`, `lint-normalization`)     | done   |
| M24  | End-to-end integration test against Postgres + MinIO                                               | done   |
| M25  | Component README cross-links + `docs/database-schema.md` + `TREE.md` refresh                       | done   |

The table above is retained as implementation history. The current package and API wiring are the source of truth for behavior.

## File placement

```text
packages/normalization/
  src/jobfitengine_normalization/
    __init__.py            # public surface
    enums.py               # StrEnum mirror of every Postgres enum (M2)
    contracts.py           # NormalizedJobVersion + children (M3)
    config.py              # FieldMappingConfig + loader (M6)
    fingerprint.py         # sha256-of-canonical-fields (M12)
    extractors/            # M7–M11
      base.py
      jsonpath.py
      regex.py
      html_to_markdown.py
      html_to_text.py
      css_selector.py
      enum_mapping.py
      enum_fuzzy.py
      literal.py
      heuristic.py
      llm.py               # versioned-prompt + completion-gateway extractor (M11)
    transformers/          # M12
      string_cleanup.py
      url_normalize.py
    normalizers/           # M13–M15, M11
      date.py
      salary.py
      boolean.py
      location.py
      language.py
      coerce.py            # CANONICAL_FIELD_COERCERS registry (M11)
    validators/            # M16
      format_check.py
      range_check.py
    pipeline.py            # NormalizationPipeline (M18)

apps/api/
  app/
    models/
      canonical.py         # Company, Job, JobVersion, JobLocation, JobLanguage (M4)
    services/
      normalization/
        service.py         # NormalizationService (M20)
    workers/
      normalization_tasks.py  # Celery wrapper (M21)
  alembic/versions/
    0002_canonical_schema.py  # extensions + enums + tables + indexes (M5)

tests/integration/
  test_normalization_e2e.py  # Postgres + MinIO E2E (M24)

apps/api/app/scripts/
  normalize_demo.py            # Postgres + MinIO demo for `make normalize-demo`

scripts/
  run_normalization_demo.py  # filesystem-only demo for `make normalize-files-demo`

config/
  portals.example.yml         # extended with `normalization:` blocks (M17)

docs/components/normalization/
  README.md                   # this file
```

## Definition of Done

Per the design spec §13, this component is ready when:

- The Alembic migration applies cleanly forward and backward on both Postgres and SQLite.
- All Pydantic contracts validate cleanly against fixtures for every configured portal.
- The seven sample raw artifacts each normalize to a valid `job_versions` row (modulo declared `extraction_errors`).
- `make normalize-demo` exits 0 against a freshly-populated `normalizer_jobs` queue.
- `make normalize-files-demo` exits 0 against the current `data/raw/ingestion/` snapshot.
- `make test-normalization` and `make lint-normalization` pass.
- `docs/components/normalization/README.md` and `packages/normalization/README.md` are updated.
- Public configuration changes are reflected in `config/portals.example.yml`.
- No unit test contacts a real LLM provider.

## Non-goals (per design spec §11)

Out of scope for MVP; revisit only after the deterministic pipeline stabilizes:

- Autonomous schema discovery
- Embedding-based semantic mapping
- ML-trained extraction models
- Active-learning systems
- Human-review workflows
- Ontology management systems
- Self-healing extractors
- Distributed processing infrastructure

## Deferred (tracked separately)

- **Taxonomy canonicalization** for `job_versions.category`, `skills`, `job_team`, `job_department`. Free text / lowercased token arrays until a taxonomy lands. Likely feeds into the deduplication and matching components.
- **Postgres FTS / `tsvector`** on `job_versions` for non-RAG keyword search. RAG already covers semantic; revisit when an admin console or exact-phrase filter needs Postgres-side matching.
## Related

- [Ingestion component](../ingestion/README.md) — produces the `normalizer_jobs` outbox this component drains.
- [Deduplication component](../deduplication/README.md) — implemented (2026-05-18);
  drains the `dedup_jobs` outbox written by this component's persistence step.
- [`docs/database-schema.md`](../../database-schema.md) — top-level relational schema for ingestion, canonical job records, and deduplication clusters.
