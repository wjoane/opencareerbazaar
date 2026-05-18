# Extraction & Normalization Pipeline — MVP Design

**Date:** 2026-05-16
**Component:** `packages/normalization` (new) + canonical job schema in `apps/api/app/models/`
**Status:** Design approved; ready for implementation plan.
**Author:** brainstormed via superpowers:brainstorming
**Upstream spec:** the user-provided "MVP Extraction & Normalization Pipeline Specification" (this conversation, 2026-05-16). That document defines the high-level pipeline (sections 1–13). This spec turns it into a concrete relational schema, persistence contract, and developer workflow grounded in the seven scraped portals already present under `data/raw/ingestion/`.
**Follow-up (M2.1):** Recursive & iterative extraction — see [`2026-05-17-recursive-iterative-extraction-design.md`](2026-05-17-recursive-iterative-extraction-design.md).

---

## 1. Context

The ingestion subsystem (shipped in iterations 1–12, see `docs/components/ingestion/README.md`) writes raw, source-specific JSON envelopes per listing to a `RawArtifactStore`. Each successful scrape creates a `raw_listing_snapshots` row and a `normalizer_jobs` outbox row in Postgres. This component consumes those `normalizer_jobs` rows and produces canonical, query-ready relational records.

The seven portals currently scraping live data, and the structured fields each exposes today:

| Portal | Driver | Salary | Location | Remote signal | Languages | Skills |
|---|---|---|---|---|---|---|
| ashby-demo | json_api | multi-tier per geography | text | embedded in location text | — | — |
| lever-palantir | json_api | — | "City, State" | — | — | — |
| realworkfromanywhere | html + ld+json | — | — | `jobLocationType` enum | — | — |
| workew | html + ld+json | — | "Remote US" | text | — | — |
| remotive | rss_feed | — | multi-country text | — | — | — |
| weworkremotely | rss_feed | — | `region` + `country` | `region` text | — | free text |
| actiris-brussels | html | hourly in body text | "9000 - Gand" | — | per-skill CEFR | — |

Most filtering attributes the product wants (visa sponsorship, work-from-anywhere day caps, company size, structured seniority) are not exposed by *any* portal today. The schema records them as nullable columns so an LLM-enrichment iteration can fill them without a migration.

## 2. Objective

Transform raw scraped envelopes into a canonical relational representation that supports:

- **Filtered job search** by employment shape, location flexibility, salary, language requirements, etc.
- **Per-listing version history** preserved across rescrapes.
- **Full extraction provenance** per spec §9 (raw value, strategy, normalization steps, validation status).
- **Partial-success persistence** per spec §10 (one bad field never fails a document).
- **Idempotent reprocessing** so the entire pipeline can be re-run safely from scratch.

Non-goals (kept from spec §11): autonomous schema discovery, embedding-based mapping, ML-trained extractors, human review workflows, ontology management.

## 3. Decisions Log

Made during the 2026-05-16 brainstorm:

| # | Decision | Rationale |
|---|---|---|
| 1 | `jobs` + `job_versions` split, one job per `(portal, external_id)` | Honors the existing `docs/database-schema.md` sketch and the `normalizer_jobs` outbox shape. Cross-portal dedup is deferred to the `deduplication` component. |
| 2 | Provenance: single `extraction_metadata jsonb` column on `job_versions` | Atomic with the row, queryable via JSONB operators, matches the spec §9 example shape exactly. |
| 3 | Salary: flat columns (`salary_min/max/currency/period/equity/commission`) | Covers ≥90% of filter queries; multi-tier sources stash full fidelity in `salary_tiers_raw jsonb`. |
| 4 | Locations + languages: child tables (not arrays/JSONB) | Handles Remotive's multi-country and Actiris' per-skill CEFR cleanly; indexable for "jobs requiring B2+ German". |
| 5 | Controlled vocabularies use Postgres native `CREATE TYPE ... AS ENUM` | User-directed override of the recommended TEXT+CHECK. Strictness valued over migration ergonomics. See [[feedback-postgres-enums]]. |
| 6 | NULL means unknown; no `unspecified` enum values | Distinguishes "didn't try" from "tried, no signal". See [[feedback-null-over-unspecified]]. |
| 7 | Aspirational fields (visa, WFA, company size) get columns now, NULL today | Avoids a migration when LLM enrichment lands; UI can pre-render the facets. |
| 8 | Errors: `extraction_errors jsonb` + `partial bool` on `job_versions` | Symmetric with ingestion's `RawScrapeResult.source_trace.partial`. |
| 9 | Dedicated `companies` table, FK from `jobs` | Lets company attributes (size, type, HQ) attach once, not per listing. |
| 10 | Demo script + Make target follow the ingestion-demo pattern (host Python, no DB) | Symmetry with `scripts/run_ingestion_demo.py`. Also add `make ingest-demo` for parity. |

Deferred (tracked in §10 below): taxonomy canonicalization for `category` / `skills` / `team` / `department`, Postgres FTS / `tsvector` for non-RAG search.

## 4. Entity Model

```mermaid
erDiagram
    ingestion_portals ||--o{ source_listing_refs : "owns"
    source_listing_refs ||--o{ raw_listing_snapshots : "snapshots"
    raw_listing_snapshots ||--|| normalizer_jobs : "queues"

    source_listing_refs ||--|| jobs : "1:1 (per portal+external_id)"
    companies ||--o{ jobs : "employs"
    jobs ||--o{ job_versions : "versioned"
    raw_listing_snapshots ||--o{ job_versions : "input to"
    job_versions ||--o{ job_locations : "located in"
    job_versions ||--o{ job_languages : "requires"
```

Pipeline orientation:

```text
Raw JSON envelope (data/raw/ingestion/...)
   │
   ▼  packages/normalization (this component)
Source-config field-mapping
   │
   ▼  extract → transform → normalize → validate
Pydantic NormalizedJobVersion + child models
   │
   ▼  app.services.normalization.NormalizationService (Postgres bridge)
companies   (upsert)
jobs        (upsert by portal_uid+external_id)
job_versions, job_locations, job_languages (insert, flip is_current)
```

## 5. Schema — Tables

### 5.1 `companies`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | `default uuid4()` |
| `name_canonical` | `text` UNIQUE | `lower(trim(name))` — dedup key for MVP |
| `display_name` | `text` NOT NULL | Source-cased name for UI |
| `website_url` | `text` NULL | |
| `logo_url` | `text` NULL | |
| `hq_country_iso2` | `char(2)` NULL | ISO 3166-1 alpha-2 |
| `company_size_bucket` | `company_size_enum` NULL | LLM-fillable |
| `company_type` | `company_type_enum` NULL | LLM-fillable |
| `created_at`, `updated_at` | `timestamptz` NOT NULL | UTC |

### 5.2 `jobs`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `company_id` | `uuid` FK → `companies.id` ON DELETE RESTRICT | |
| `portal_uid` | `uuid` FK → `ingestion_portals.id` ON DELETE RESTRICT | |
| `external_id` | `text` NOT NULL | From source listing |
| `canonical_url` | `text` NOT NULL | |
| `source_listing_ref_uid` | `uuid` FK → `source_listing_refs.id` ON DELETE RESTRICT | Link to ingestion lineage |
| `status` | `job_status_enum` NOT NULL DEFAULT `'active'` | `active | possibly_inactive | inactive | closed | draft` |
| `first_seen_at` | `timestamptz` NOT NULL | |
| `last_seen_at` | `timestamptz` NOT NULL | |
| `created_at`, `updated_at` | `timestamptz` NOT NULL | |

Constraints:
- `UNIQUE (portal_uid, external_id)` — one job per source listing.
- `UNIQUE (source_listing_ref_uid)` — symmetric with the 1:1 from ingestion.

### 5.3 `job_versions`

Headline table. One row per content-hash change of the upstream raw snapshot.

**Identity & lineage:**
| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `job_id` | `uuid` FK → `jobs.id` ON DELETE CASCADE | |
| `raw_snapshot_uid` | `uuid` FK → `raw_listing_snapshots.id` ON DELETE RESTRICT | The immutable input |
| `normalizer_job_uid` | `uuid` FK → `normalizer_jobs.id` ON DELETE SET NULL | The consumed queue row |
| `content_hash` | `text` NOT NULL | Equal to `raw_listing_snapshots.content_hash` |
| `is_current` | `bool` NOT NULL DEFAULT `false` | Exactly one `true` per `job_id` (partial unique index) |
| `normalization_status` | `normalization_status_enum` NOT NULL | `pending | completed | failed` |
| `normalized_at` | `timestamptz` NOT NULL | |
| `normalizer_version` | `text` NOT NULL | Code-level version. Intentionally denormalized: also written to `extraction_metadata._meta.normalizer_version` for full provenance. The column exists for cheap filter queries ("re-normalize everything not yet on v1.2"); the JSONB key carries it inside the immutable provenance document. |

**Display & identity:**
| Column | Type | Notes |
|---|---|---|
| `title` | `text` NOT NULL | |
| `description_markdown` | `text` NOT NULL | Primary stored form (HTML → markdown) |
| `description_plain` | `text` NULL | For NLP / future FTS |
| `apply_url` | `text` NULL | |
| `posted_at` | `timestamptz` NULL | Normalized UTC |
| `valid_through` | `timestamptz` NULL | |
| `source_url` | `text` NOT NULL | Canonical listing URL at this version |
| `language_of_listing` | `char(2)` NULL | ISO 639-1, via `langdetect` |

**Employment shape:**
| Column | Type | Notes |
|---|---|---|
| `employment_type` | `employment_type_enum` NULL | `full_time | part_time | contract | internship | temporary | freelance | volunteer` |
| `contract_term` | `contract_term_enum` NULL | `permanent | fixed_term | temporary | seasonal | apprenticeship` |
| `seniority` | `seniority_enum` NULL | `intern | junior | mid | senior | lead | principal | staff | director | executive` |
| `category` | `text` NULL | Free text; canonicalization deferred |
| `job_team` | `text` NULL | Free text; canonicalization deferred |
| `job_department` | `text` NULL | Free text; canonicalization deferred |

**Location flexibility:**
| Column | Type | Notes |
|---|---|---|
| `remote_policy` | `remote_policy_enum` NULL | `remote | hybrid | onsite` |
| `work_from_anywhere` | `wfa_policy_enum` NULL | `none | unlimited | capped` (`none` = explicitly stated no WFA) |
| `wfa_days_per_year` | `int` NULL | `CHECK (BETWEEN 0 AND 366)` |
| `timezone_overlap_hours` | `int` NULL | `CHECK (BETWEEN 0 AND 24)` |
| `relocation_offered` | `bool` NULL | |
| `visa_sponsorship` | `visa_sponsorship_enum` NULL | `offered | not_offered | case_by_case` |

**Compensation:**
| Column | Type | Notes |
|---|---|---|
| `salary_min` | `numeric(12,2)` NULL | `CHECK (>= 0)` |
| `salary_max` | `numeric(12,2)` NULL | `CHECK (>= 0)` |
| `salary_currency` | `char(3)` NULL | ISO 4217 |
| `salary_period` | `salary_period_enum` NULL | `yearly | monthly | weekly | daily | hourly | one_time` |
| `salary_equity` | `bool` NULL | |
| `salary_commission` | `bool` NULL | |
| `salary_tiers_raw` | `jsonb` NULL | Full multi-tier comp for sources like Ashby |

**Experience & skills:**
| Column | Type | Notes |
|---|---|---|
| `experience_min_years` | `numeric(4,1)` NULL | `CHECK (BETWEEN 0 AND 80)` |
| `experience_max_years` | `numeric(4,1)` NULL | |
| `education_min` | `education_level_enum` NULL | `none | high_school | associate | bachelor | master | phd` (`none` = explicit "no degree required") |
| `skills_raw` | `text` NULL | Source free text |
| `skills` | `text[]` NULL | Lowercased tokens; canonicalization deferred |

**Provenance & errors:**
| Column | Type | Notes |
|---|---|---|
| `extraction_metadata` | `jsonb` NOT NULL | Spec §9 shape, keyed by output column |
| `extraction_errors` | `jsonb` NOT NULL DEFAULT `'[]'` | Array of failed-field records |
| `partial` | `bool` NOT NULL DEFAULT `false` | `CHECK (partial = false OR jsonb_array_length(extraction_errors) > 0)` |
| `fingerprint_hash` | `text` NOT NULL | `sha256(title|company|primary_location|salary|...)` — primes future dedup |
| `created_at` | `timestamptz` NOT NULL | |

**Cross-cutting CHECK:**
```sql
ALTER TABLE job_versions ADD CONSTRAINT ck_job_versions_salary_range
  CHECK (salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max);
ALTER TABLE job_versions ADD CONSTRAINT ck_job_versions_experience_range
  CHECK (experience_min_years IS NULL OR experience_max_years IS NULL
         OR experience_min_years <= experience_max_years);
ALTER TABLE job_versions ADD CONSTRAINT uq_job_versions_job_content
  UNIQUE (job_id, content_hash);
```

### 5.4 `job_locations`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `job_version_id` | `uuid` FK → `job_versions.id` ON DELETE CASCADE | |
| `country_iso2` | `char(2)` NULL | NULL for "Anywhere in the World" |
| `region` | `text` NULL | State/region code or name |
| `city` | `text` NULL | |
| `raw_text` | `text` NOT NULL | Source's own string |
| `is_primary` | `bool` NOT NULL DEFAULT `false` | |

Constraints:
- `UNIQUE (job_version_id, country_iso2, COALESCE(city, ''))`.

### 5.5 `job_languages`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `job_version_id` | `uuid` FK → `job_versions.id` ON DELETE CASCADE | |
| `language_iso639_1` | `char(2)` NOT NULL | |
| `level` | `cefr_level_enum` NULL | `a1 | a2 | b1 | b2 | c1 | c2 | native` |
| `requirement` | `language_requirement_enum` NOT NULL | `required | preferred | nice_to_have` |
| `skills_breakdown` | `jsonb` NULL | `{understand, write, read, speak}` per-skill CEFR (Actiris only) |
| `raw_text` | `text` NOT NULL | |

Constraints:
- `UNIQUE (job_version_id, language_iso639_1)`.

## 6. Enum Catalog

All enums declared as Postgres native types via `CREATE TYPE ... AS ENUM (...)` and mirrored in Python as `StrEnum` subclasses living in `packages/normalization/src/jobfitengine_normalization/enums.py` (single source of truth for Pydantic contracts and DB columns).

| Type | Values |
|---|---|
| `job_status_enum` | `draft, active, possibly_inactive, inactive, closed` |
| `normalization_status_enum` | `pending, completed, failed` |
| `employment_type_enum` | `full_time, part_time, contract, internship, temporary, freelance, volunteer` |
| `contract_term_enum` | `permanent, fixed_term, temporary, seasonal, apprenticeship` |
| `seniority_enum` | `intern, junior, mid, senior, lead, principal, staff, director, executive` |
| `remote_policy_enum` | `remote, hybrid, onsite` |
| `wfa_policy_enum` | `none, unlimited, capped` |
| `visa_sponsorship_enum` | `offered, not_offered, case_by_case` |
| `salary_period_enum` | `yearly, monthly, weekly, daily, hourly, one_time` |
| `education_level_enum` | `none, high_school, associate, bachelor, master, phd` |
| `cefr_level_enum` | `a1, a2, b1, b2, c1, c2, native` |
| `language_requirement_enum` | `required, preferred, nice_to_have` |
| `company_size_enum` | `1-10, 11-50, 51-200, 201-500, 501-1000, 1001-5000, 5001+` |
| `company_type_enum` | `startup, scaleup, enterprise, agency, non_profit, government, educational` |
| `extraction_strategy_enum` | `jsonpath, jmespath, html_to_markdown, regex, css_selector, xpath, enum_mapping, heuristic, llm, literal` |
| `validation_status_enum` | `valid, invalid, missing, skipped` |

The last two enums are not stored as columns; they appear only inside `job_versions.extraction_metadata` and `job_versions.extraction_errors` JSONB documents. Listing them centrally keeps the Pydantic validators and the JSON payloads in sync.

`NULL` is used for "unknown / missing" on every nullable enum column — no `unspecified` sentinel value exists anywhere in the catalog (see [[feedback-null-over-unspecified]]).

## 7. Indexes

Partial indexes scoped to `is_current` keep facet queries hitting the live working set rather than the full version history.

```sql
CREATE UNIQUE INDEX ux_job_versions_current
  ON job_versions (job_id) WHERE is_current;

CREATE INDEX ix_job_versions_facets
  ON job_versions (employment_type, seniority, remote_policy, posted_at DESC)
  WHERE is_current;

CREATE INDEX ix_job_versions_salary
  ON job_versions (salary_currency, salary_period, salary_min, salary_max)
  WHERE is_current AND salary_min IS NOT NULL;

CREATE INDEX ix_job_versions_visa
  ON job_versions (visa_sponsorship)
  WHERE is_current AND visa_sponsorship IS NOT NULL;

CREATE INDEX ix_job_versions_wfa
  ON job_versions (work_from_anywhere, wfa_days_per_year)
  WHERE is_current AND work_from_anywhere IS NOT NULL;

CREATE INDEX ix_job_versions_posted
  ON job_versions (posted_at DESC)
  WHERE is_current;

CREATE INDEX ix_job_versions_extraction_metadata_gin
  ON job_versions USING gin (extraction_metadata jsonb_path_ops);

CREATE INDEX ix_job_versions_skills_gin
  ON job_versions USING gin (skills)
  WHERE is_current AND skills IS NOT NULL;

CREATE INDEX ix_job_versions_fingerprint
  ON job_versions (fingerprint_hash)
  WHERE is_current;

CREATE UNIQUE INDEX ux_jobs_portal_external
  ON jobs (portal_uid, external_id);

CREATE INDEX ix_jobs_company_status
  ON jobs (company_id, status)
  WHERE status = 'active';

CREATE INDEX ix_companies_country_size
  ON companies (hq_country_iso2, company_size_bucket);

CREATE INDEX ix_job_locations_country
  ON job_locations (country_iso2)
  WHERE country_iso2 IS NOT NULL;

CREATE INDEX ix_job_locations_city_trgm
  ON job_locations USING gin (city gin_trgm_ops)
  WHERE city IS NOT NULL;

CREATE INDEX ix_job_languages_lang_level
  ON job_languages (language_iso639_1, level);
```

**Extension dependencies** (one-off migration before the canonical-schema migration):
```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;  -- powers ix_job_locations_city_trgm
```

`pgcrypto` is *not* required: existing models default `uuid` columns to Python-side `uuid.uuid4()` via SQLAlchemy, not the DB-side `gen_random_uuid()`. Same convention here.

## 8. Pipeline Contract & Idempotency

### 8.1 Package boundary

```text
packages/normalization/                 (NEW, SQLAlchemy-free)
  src/jobfitengine_normalization/
    __init__.py
    contracts.py            # Pydantic: NormalizedJobVersion, NormalizedLocation, NormalizedLanguage
    enums.py                # StrEnum mirror of every Postgres enum
    config.py               # FieldMappingConfig (loaded from portals.yml extension)
    extractors/             # one module per strategy: jsonpath, regex, html_to_markdown, ...
    transformers/           # string_cleanup, enum_mapping, url_normalize, html_to_markdown
    normalizers/            # date, salary, boolean, location, language
    validators/             # type, format, range, enum
    pipeline.py             # NormalizationPipeline (analog of IngestionPipeline)
    fingerprint.py          # sha256-of-canonical-fields helper
  tests/
    fixtures/               # one raw envelope per portal (small)
    test_extractors_*.py
    test_normalizers_*.py
    test_pipeline_<portal>_fixture.py
```

```text
apps/api/app/                           (extends existing layout)
  models/
    canonical.py            # NEW: Company, Job, JobVersion, JobLocation, JobLanguage
    ingestion.py            # existing
  services/
    normalization/
      __init__.py
      service.py            # NormalizationService — wraps pipeline + SQLAlchemy upsert
  workers/
    normalization_tasks.py  # NEW: normalize_listing(normalizer_job_id)
  alembic/versions/
    0002_canonical_schema.py    # extensions + enums + tables + indexes
```

The package never imports SQLAlchemy. Persistence lives in `app.services.normalization.NormalizationService`, mirroring the iteration-10 ingestion split.

### 8.2 Source-configuration shape

A per-portal field-mapping config (the spec §3 / §8 contract) lives **inside each portal entry** of `config/portals.example.yml`, under a new top-level `normalization` block — sibling to the existing `scraping` block. This keeps each portal's definition in one file and mirrors the convention already established by `scraping.fields`. If the file grows unwieldy past ~10 portals, splitting to `config/normalization.example.yml` keyed by `portal_id` becomes a clean refactor — but starting split is premature.

The Pydantic model `FieldMappingConfig` captures:
- `fields: dict[str, list[FieldStrategy]]` — ordered fallback strategies per output column.
- `enum_mappings: dict[str, dict[str, str]]` — fuzzy mapping tables (per the spec §5: "Mappings should preferably be fuzzy whenever it makes sense").
- `llm: LLMNormalizationConfig | None` — optional fallback strategy with prompt key, timeout, retries.

### 8.3 Idempotency rules

1. `UNIQUE (job_id, content_hash)` on `job_versions` makes re-running the same `NormalizerJob` a no-op.
2. The `is_current` flip is a single transaction; the partial unique index `ux_job_versions_current` turns races into constraint violations that Celery's `autoretry_for=(Exception,)` cleans up.
3. `companies` upserted via `INSERT ... ON CONFLICT (name_canonical) DO UPDATE` collapses concurrent inserts.
4. `jobs` upserted via `INSERT ... ON CONFLICT (portal_uid, external_id) DO UPDATE SET last_seen_at = EXCLUDED.last_seen_at`.
5. Child rows (`job_locations`, `job_languages`) are wiped-and-rewritten per version — cheaper than diffing and trivially correct.
6. Per-field failures push to `extraction_errors`, set `partial=true`, and the version still inserts (spec §10).
7. Pipeline-level failures insert a `job_versions` row with `normalization_status='failed'` for audit; downstream consumers filter on `normalization_status='completed' AND is_current`.
8. Bumping `NORMALIZER_VERSION` and re-queueing every `NormalizerJob` produces a new version row per snapshot **only if the output changes** — the `(job_id, content_hash)` uniqueness gate prevents output-stable reruns from polluting the version history.

### 8.4 Celery task surface

```python
@celery_app.task(autoretry_for=(Exception,), max_retries=3, retry_backoff=True)
def normalize_listing(normalizer_job_id: str) -> None:
    """Consume one normalizer_jobs row, produce one job_versions row."""
```

A scheduler tick (`dispatch_due_normalizer_jobs`, paired with `dispatch_due_portal_scans`) drains queued jobs in FIFO order with portal-level concurrency caps mirroring the rate-limit treatment ingestion already does.

## 9. Demo Script & Make Targets

Symmetric with `scripts/run_ingestion_demo.py`: host Python, no Docker, no Postgres. The demo serializes Pydantic outputs to JSON under `data/processed/normalization/`.

```text
scripts/run_normalization_demo.py
─────────────────────────────────
Reads:  data/raw/ingestion/<portal>/<yyyy>/<mm>/<dd>/<external_id>/<snapshot_id>.json
        config/portals.example.yml  (for field-mapping configs)
Writes: data/processed/normalization/<portal>/<yyyy>/<mm>/<dd>/<external_id>/<snapshot_id>.json
        data/processed/normalization/_summary.json
                 ├─ per-portal counts (processed / completed / partial / failed)
                 ├─ per-field extraction-strategy histogram
                 └─ per-field validation-failure histogram
```

Output path mirrors the ingestion `data/raw/ingestion/...` layout so the two demo flows produce parallel directory trees for easy diffing.

CLI:
```bash
python scripts/run_normalization_demo.py
python scripts/run_normalization_demo.py --portal lever-palantir --portal ashby-demo
python scripts/run_normalization_demo.py --in ./data/raw/ingestion --out ./tmp/norm --limit 5
```

Make targets (added to existing `Makefile`):
```make
ingest-demo:
	$(LOCAL_PY) scripts/run_ingestion_demo.py

normalize-demo:
	$(LOCAL_PY) scripts/run_normalization_demo.py

normalize-demo-portal:
	@test -n "$(portal)" || (echo "Usage: make normalize-demo-portal portal=lever-palantir" && exit 1)
	$(LOCAL_PY) scripts/run_normalization_demo.py --portal $(portal)

test-normalization:
	cd packages/normalization && $(LOCAL_PY) -m pytest

lint-normalization:
	cd packages/normalization && $(LOCAL_PY) -m ruff check .
	cd packages/normalization && $(LOCAL_PY) -m pylint src/jobfitengine_normalization tests

# Extend aggregators:
test-packages: test-ingestion test-normalization
lint-packages: lint-ingestion lint-normalization
```

The `make help` section gains:
```
  make ingest-demo                           Scrape every enabled portal into data/raw/ingestion
  make normalize-demo                        Normalize every raw artifact under data/raw/ingestion
  make normalize-demo-portal portal=<id>     Same, restricted to one portal
  make test-normalization                    Run normalization package tests
```

## 10. Deferred Work Register

Tracked tasks (see TaskList):
- **#8 — Taxonomy-based canonicalization** for `job_versions.category`, `skills`, `job_team`, `job_department`. Until then these are free text / lowercased token arrays. Likely feeds into deduplication and matching.
- **#9 — Postgres FTS / `tsvector`** on `job_versions` for non-RAG keyword search. RAG already covers semantic; revisit when an admin console or exact-phrase filter needs Postgres-side matching.

Other explicit non-goals (per spec §11) — not even tracked, by design:
- Autonomous schema discovery / embedding-based mapping / ML-trained extractors / active learning / human review workflows / ontology management / self-healing extractors / distributed processing infrastructure.

## 11. Risks & Open Questions

| # | Risk | Mitigation |
|---|---|---|
| R1 | `ALTER TYPE ADD VALUE` is non-transactional and awkward in Alembic | Each new enum value migration uses `with op.get_context().autocommit_block(): op.execute("ALTER TYPE ...")`. Codified in [[feedback-postgres-enums]]. |
| R2 | LLM fallback strategy may regress over time without an eval set | Out of scope for the MVP — explicitly listed as a non-goal. Once any field's LLM strategy is enabled, an eval set lands in the same PR. |
| R3 | The `companies` dedup-by-`lower(trim(name))` rule will collide on common names ("Stripe" the SaaS vs "Stripe" a clothing brand) | Acceptable for MVP — the deduplication component will introduce fuzzy/embedding-based merge later. Today's collisions are vanishingly rare in the seven configured portals. |
| R4 | `skills text[]` containment indexes degrade past ~1M rows | Reassess if/when scale demands a separate `job_skills` child + skill-taxonomy table (deferred task #8). |
| R5 | Postgres native ENUMs require coordinated deploys for value additions | Accepted: see decision #5. |

No open questions remain — all design decisions are resolved.

## 12. Implementation Sequence (preview)

A detailed implementation plan will be produced by `superpowers:writing-plans` next. High-level milestone order:

1. New Alembic migration `0002_canonical_schema` (extensions + enums + tables + indexes).
2. `packages/normalization` package scaffold + `enums.py` + `contracts.py` Pydantic models.
3. Per-strategy extractors with deterministic unit tests on tiny fixtures.
4. Per-field normalizers (date, salary, boolean, location, language) with unit tests.
5. `NormalizationPipeline` wiring + per-portal fixture tests against the seven sample raw artifacts.
6. `app.services.normalization.NormalizationService` (SQLAlchemy persistence layer).
7. `apps/api/app/workers/normalization_tasks.py` (Celery wrapper + scheduler).
8. `scripts/run_normalization_demo.py` + Make targets.
9. End-to-end integration test (Postgres + MinIO compose stack), analogous to `tests/integration/test_ingestion_e2e.py`.
10. Component README at `docs/components/normalization/README.md` documenting the boundary, configuration shape, and operational glue.

## 13. Definition of Done

A change in this component is ready when:
- A new migration applies cleanly forward and back on Postgres and (for unit tests) SQLite.
- All Pydantic contracts validate cleanly against fixtures for every configured portal.
- The seven sample raw artifacts each normalize to a valid `job_versions` row (modulo declared `extraction_errors`).
- `make normalize-demo` exits 0 against the current `data/raw/ingestion/` snapshot.
- `make test-normalization` passes.
- The component README is updated.
- Public configuration changes are reflected in `config/portals.example.yml`.
- No unit test contacts a real LLM provider.
