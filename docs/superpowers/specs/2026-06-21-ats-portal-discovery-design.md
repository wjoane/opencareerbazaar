# ATS portal discovery & detection

**Date:** 2026-06-21
**Status:** Approved

---

## Context

Today every source in `config/portals.yml` is a fixed board: a concrete
`base_url` + `start_urls` that resolve to one stream of listings. Some of those
sources are already applicant-tracking systems (ATS) configured for a *single*
company — `smartrecruiters` (`/v1/companies/smartrecruiters/postings`),
`teamtailor`, `personio` — with the company hardcoded into the URL.

We want first-class support for ATS systems (Ashby, Lever, Greenhouse, …) as
**templated** portals: one config per ATS system with a `{site}` placeholder,
expanded at discovery time across a **dynamically built** set of companies. The
company list grows from a new **detection step**: when a listing scraped from a
non-ATS aggregator points at an ATS board, we register that company's ATS slug
and skip normalizing the aggregator copy, letting the ATS board scraper ingest
the authoritative version.

### How the pipeline works today (the ground we build on)

1. **Scheduler** (`PortalSchedulerService.find_due_portal_ids`) iterates the
   `PortalConfig` objects from `portals.yml` (`doc.enabled_portals()`); one
   `IngestionPortal` row per portal slug. Discovery is dispatched per portal.
2. **Discovery** (`DiscoveryRunService.run_for_portal` → `DiscoveryService`)
   paginates a portal and yields `DiscoveredListing` objects carrying
   `listing_url`, `canonical_url`, `external_id`, `source_page_url`. It upserts
   `source_listing_refs` and enqueues `scrape_jobs`. **No detail fields exist
   yet at this point** — there is no `apply_url`.
3. **Scrape** (`ScrapeWorkerService.run_one`) fetches/reads the detail, maps the
   portal's `scraping.fields` into a `RawListingSnapshot`, and enqueues a
   `NormalizerJob` only when content changes.
4. **Normalize** (`normalize_listing_callable`) loads the snapshot, runs the
   LLM-bearing `NormalizationPipeline` → `NormalizedJobVersion`, then
   `NormalizationService.persist` writes `companies`/`jobs`/`job_versions` and
   enqueues a `DedupJob`.

`apply_url` (and the company name / description) only exist **after** the
scrape, in the raw snapshot. For the currently-configured aggregators the ATS
link lives in that scraped `apply_url`, not in the discovered URL. That single
fact fixes where detection must run.

### Dependency: company deduplication Phase 1

This feature builds directly on the **approved** company-dedup Phase 1
(`docs/superpowers/specs/2026-06-21-company-dedup-design.md`), which is **not yet
implemented**. It must ship first because this feature consumes:

- `CompanyResolver` — to resolve/create the employer behind an ATS posting.
- `Company.match_key` / `Company.domain` — the resolution keys.
- `packages/deduplication/.../company_identity.py` and its
  `ATS_DOMAIN_DENYLIST` — which this feature **refactors into a structured ATS
  registry** (the denylist becomes a derived view of the registry).

---

## Decision summary

- **One detection stage, pre-normalization.** Detection runs in the normalizer,
  after the scrape (raw snapshot exists) and **before** the expensive LLM
  pipeline, so a skip avoids that cost. It subsumes the "discovery-time" case by
  also checking the discovered `canonical_url`.
- **One portal per ATS system, iterate companies.** A templated `PortalConfig`
  with a `{site}` placeholder; discovery expands it across all companies
  registered to that ATS, under a single `IngestionPortal` (shared per-host rate
  limit). Reuses the existing discovery/scrape machinery unchanged.
- **ATS registry is the single source of truth** for host→system+slug mapping;
  the dedup denylist is derived from it so the two never drift.
- **Forward-compatible, additive.** New nullable `Company` columns; a new
  free-text `normalizer_jobs` status value (`skipped`); no destructive changes.
- **Sequenced delivery:** dedup Phase 1 → registry → company columns → detection
  → Ashby vertical slice → Lever → Greenhouse.

### Goals / non-goals

**Goals**
- Detect ATS links on aggregator listings and register the company's ATS slug.
- Skip normalizing the aggregator copy when an ATS board will own the listing.
- Ingest ATS boards generically via templated portals expanded per company.
- Keep ATS-board jobs flowing normally (never self-skip).

**Non-goals (this spec)**
- Migrating existing single-company ATS portals (smartrecruiters/teamtailor/
  personio) to the templated form — later.
- Marking aggregator `source_listing_refs` to skip the *re-fetch* (the skip
  already avoids the expensive normalize; re-fetch is rate-limited and only
  re-triggers on content change) — later optimization.
- Greenhouse-style `external_id` namespacing lands with Greenhouse (M5), not
  before; Ashby/Lever use globally-unique IDs.
- Any UI/admin surface for ATS companies.

---

## Architecture

### Components

| Layer | File | Change |
|---|---|---|
| ATS registry (pure) | `packages/deduplication/.../ats_registry.py` (new) | `AtsSystem`, `ATS_REGISTRY`, `match_ats(url) -> AtsHit \| None` |
| Denylist (pure) | `packages/deduplication/.../company_identity.py` | Derive `ATS_DOMAIN_DENYLIST` from the registry |
| Portal config schema | `packages/ingestion/.../config.py` | `AtsTemplateConfig` + `PortalConfig.ats`; `{site}` materialization |
| Detection fields (pure) | `packages/normalization/.../detection_fields.py` (new) | Cheap, non-LLM extraction of `company_name`/`apply_url`/`description_*` |
| Company columns | `apps/api/app/models/canonical.py` | `ats_portal`, `ats_slug` (indexed, non-unique) |
| Migration | `apps/api/alembic/versions/0008_company_ats_fields.py` (down_revision `0007_company_match_keys`) | Add columns + index |
| Detection service | `apps/api/app/services/normalization/ats_detection.py` (new) | `AtsDetectionService.detect(...)` |
| Normalizer wiring | `apps/api/app/workers/normalization_tasks.py` | Run detection before the pipeline; `skipped` status |
| Discovery expansion | `apps/api/app/services/ingestion/discovery_run.py` | `run_for_portal` expands ATS templates per company |
| ATS portals | `config/portals.yml` | Ashby (M4), then Lever + Greenhouse (M5) |

The pure/orchestration split mirrors the rest of the codebase: stdlib-only
helpers in `packages/`, SQLAlchemy-querying services in `apps/api`.

---

## Detailed design

### 1. ATS registry (`packages/deduplication/.../ats_registry.py`)

Pure, stdlib-only. The authoritative map of ATS systems.

```python
@dataclass(frozen=True)
class AtsSystem:
    system_id: str                  # "ashby"
    host_suffixes: tuple[str, ...]  # ("ashbyhq.com",) — host match + denylist source
    slug_pattern: re.Pattern[str]   # named group "slug"

@dataclass(frozen=True)
class AtsHit:
    system_id: str
    slug: str

ATS_REGISTRY: dict[str, AtsSystem]                      # keyed by system_id
def match_ats(url: str | None) -> AtsHit | None: ...    # host suffix match → slug
```

- `match_ats` parses the host, finds the first system whose `host_suffixes`
  match (suffix-aware), applies that system's `slug_pattern`, and returns
  `AtsHit(system_id, slug)` or `None`. Slug is validated as URL-safe
  (`[^/?#]+`); a missing/blank slug yields `None`.
- Slug patterns (v1 = Ashby only; Lever/Greenhouse added in M5):
  - **ashby:** `ashbyhq\.com/(?P<slug>[^/?#]+)` — `jobs.ashbyhq.com/Deel/<uuid>/application` → `Deel`.
  - **lever:** `lever\.co/(?:v0/postings/)?(?P<slug>[^/?#]+)`.
  - **greenhouse:** `greenhouse\.io/(?:embed/job_app\?(?:[^#]*&)?for=|[^/?#]*/)?(?P<slug>[^/?#&]+)`.
- `ATS_DOMAIN_DENYLIST` in `company_identity.py` is rebuilt as
  `frozenset(s for sys in ATS_REGISTRY.values() for s in sys.host_suffixes)`
  **unioned** with the non-templated ATS/aggregator hosts the denylist already
  carries (workable, recruitee, bamboohr, …). The dedup-Phase-1 denylist tests
  continue to pass.

### 2. Templated portal config (`packages/ingestion/.../config.py`)

```python
class AtsTemplateConfig(_Strict):
    system: str   # must equal an ATS_REGISTRY system_id
```

- `PortalConfig` gains `ats: AtsTemplateConfig | None = None`.
- A portal with `ats` set is a **template**: its `base_url`, `start_urls`,
  `detail_url_template`, and pagination `url_template` may contain the literal
  token `{site}`. Validation: when `ats` is set, at least one of those fields
  must contain `{site}`, and `ats.system` must be a known registry id.
- **Materialization** is a pure helper
  `materialize_ats_portal(portal: PortalConfig, slug: str) -> PortalConfig`:
  deep-copies the config replacing the substring `{site}` with `slug`
  (`str.replace`, **not** `.format` — so `{external_id}`/`{page}`/`{cursor}`
  survive untouched). The slug is asserted URL-safe before substitution. The
  result is an ordinary concrete `PortalConfig` the existing machinery runs
  with no further awareness of ATS.

### 3. Detection fields (`packages/normalization/.../detection_fields.py`)

A cheap pre-pass so detection never pays for LLM extraction.

```python
@dataclass(frozen=True)
class DetectionFields:
    company_name: str | None
    apply_url: str | None
    description_html: str | None

def extract_detection_fields(
    *, envelope: dict, config: FieldMappingConfig
) -> DetectionFields: ...
```

- Runs the existing extractor strategies for the canonical fields
  `company_name`, `apply_url`, and `description_html`, **skipping any
  `strategy: llm`**. `scan_description` reads `href`s out of that HTML (and
  applies `match_ats` to any bare URLs in its text). Reuses
  `JsonPathExtractor`, `CssSelectorExtractor`, `LiteralExtractor`, etc. — the
  same instances the pipeline uses — so portal field contracts are honored.
- Pure and SQLAlchemy-free, matching the normalization package boundary.

### 4. Company columns (`apps/api/app/models/canonical.py`)

Add to `companies`, both `nullable=True`, **non-unique**:

- `ats_portal: str | None` — the ATS `system_id` the company is registered on.
- `ats_slug: str | None` — the company's slug/site on that ATS.

Indexed together (`ix_companies_ats_portal_slug` on `(ats_portal, ats_slug)`)
to serve the discovery query. **Non-unique** by design: dedup Phase 1 is
forward-only and may leave duplicate company rows; discovery selects
**distinct** slugs per system so duplicates don't double-scrape. Migration
`0008_company_ats_fields` adds columns + index only — no backfill (all NULL).

### 5. Detection service (`apps/api/app/services/normalization/ats_detection.py`)

```python
@dataclass(frozen=True)
class AtsDetectionResult:
    skipped: bool
    reason: str | None
    company_id: uuid.UUID | None
    ats_system: str | None
    ats_slug: str | None

class AtsDetectionService:
    def __init__(self, session: Session) -> None: ...
    def detect(self, *, is_ats_portal: bool, envelope: dict,
               config: FieldMappingConfig, canonical_url: str) -> AtsDetectionResult: ...
```

Flush-only; the caller (normalizer task) owns the transaction — same contract as
`NormalizationService`. Algorithm:

```
if is_ats_portal:                       # guard: ATS boards are authoritative
    return continue                     # never skip

f = extract_detection_fields(envelope, config)
company = CompanyResolver(s).resolve(name=f.company_name) if f.company_name else None
if company is not None and company.ats_portal is not None:
    return SKIP("company already on ATS", company)

hit = match_ats(f.apply_url) or match_ats(canonical_url) or scan_description(f.description_html)
if hit is not None:
    if company is None:
        company = CompanyResolver(s).resolve(name=f.company_name or hit.slug)
    if company.ats_portal is None:
        company.ats_portal, company.ats_slug = hit.system_id, hit.slug
    return SKIP("ATS link detected", company, hit)

return CONTINUE                          # no ATS; normalization (and its
                                         # _upsert_company) proceeds as today
```

- The **"company already on ATS"** tier matches by `match_key` only, which a
  forward-only dedup can share across *genuinely distinct employers*. It
  therefore skips on the name alone **only when that name is unambiguous** — if
  the same-key rows carry more than one distinct non-null `domain`, the name
  maps to multiple employers and the listing continues to normalization
  instead. Rationale: a false skip silently drops a real job, while a false
  continue only yields a possibly-redundant version that downstream dedup
  reconciles. The link tiers below (`apply_url` / `canonical_url` /
  description scan) are exact and are unaffected.
- `scan_description(html)` extracts `href`s and returns the first `match_ats`
  hit, or `None`.
- **Continue path creates no company** — that stays in
  `NormalizationService._upsert_company` (idempotent via `CompanyResolver`), so
  detection adds no double-write on the common path.
- `match_ats` deliberately also checks `canonical_url`, folding the
  discovery-time case into this one stage.

### 6. Normalizer wiring (`apps/api/app/workers/normalization_tasks.py`)

Inside `normalize_listing_callable`, after the artifact is loaded into
`envelope` and before `_run_normalization_pipeline`:

```python
portal_cfg = load_portal_config(config_path).find(portal.portal_id)
result = AtsDetectionService(s).detect(
    is_ats_portal=portal_cfg.ats is not None,
    envelope=envelope,
    config=configs[portal.portal_id],
    canonical_url=envelope["canonical_url"],
)
if result.skipped:
    norm_job.status = "skipped"
    norm_job.completed_at = _utcnow()
    s.commit()
    log.info("normalization skipped (ATS detected)", reason=result.reason, ...)
    return
# else: pipeline + persist as today
```

- `normalizer_jobs.status` is a free-text `String(32)` (no enum/CHECK), so
  adding `skipped` needs **no migration** — only the model docstring's status
  list and the README are updated. A skipped job writes **no `JobVersion` and no
  `DedupJob`**.
- The detection failure surface is the same `try/except` as the rest of the
  task, so a detection error lands the job in `failed` like any pre-persist
  error.

### 7. Discovery expansion (`apps/api/app/services/ingestion/discovery_run.py`)

`run_for_portal` branches at the top:

```python
def run_for_portal(self, portal, *, mode):
    if portal.ats is not None:
        return self._run_ats_portal(portal, mode=mode)
    ... existing body ...
```

`_run_ats_portal`:
- Upserts the one `IngestionPortal` and opens **one** `IngestionRun` for the ATS
  portal (counts aggregated across companies).
- Loads `SELECT DISTINCT ats_slug FROM companies WHERE ats_portal = portal.id
  AND ats_slug IS NOT NULL`.
- For each slug: `concrete = materialize_ats_portal(portal, slug)`; run a fresh
  `DiscoveryService` (full/incremental, with per-portal `seen_external_ids` for
  incremental) and the existing `_enqueue` against the ATS `portal_uid`.
- Aggregates `discovered`/`enqueued`, then marks the run completed (or failed).
- Zero registered companies ⇒ a clean, empty completed run; subsequent runs pick
  up newly-registered companies. ATS portals set
  `discovery.incremental.interval_minutes` so the (growing) company set is
  re-swept on the incremental cadence.

**external_id collisions:** under one `portal_uid`,
`uq_source_listing_refs_portal_external` requires unique `external_id`. Ashby and
Lever IDs are globally-unique UUIDs → safe. Greenhouse numeric IDs are per-board
→ M5 introduces a per-system `namespace_external_id(slug, id)` applied at the
ref level (not at feed-part selection, which still matches the raw id).

---

## Testing (deterministic, no live services)

Per `AGENTS.md`: unit tests call no real LLM; SQLite in-memory `db` fixture;
fake HTTP client for discovery.

- **Registry:** `match_ats` table tests (ashby/lever/greenhouse sample URLs →
  expected `(system, slug)`; non-ATS → `None`); denylist-parity test (every
  registry host appears in `ATS_DOMAIN_DENYLIST`; dedup-Phase-1 denylist cases
  still pass).
- **Config:** `{site}` validation (rejects `ats` without a `{site}` token,
  rejects unknown `ats.system`); `materialize_ats_portal` leaves
  `{external_id}`/`{page}` intact and substitutes only `{site}`.
- **Detection fields:** extracts `company_name`/`apply_url`/`description_html`
  via non-LLM strategies; ignores `llm` strategies.
- **Detection service:** one test per decision branch — ATS-portal guard never
  skips; company-already-on-ATS skips; apply_url hit registers + skips;
  canonical_url hit; description-scan hit; no-ATS continues; skip writes no
  `JobVersion`/`DedupJob`; sets `ats_portal`/`ats_slug` exactly once.
- **Normalizer wiring:** skip sets `normalizer_jobs.status = "skipped"` and
  enqueues no dedup; continue path normalizes as before.
- **Discovery expansion:** one ATS portal + two registered companies →
  per-company materialized boards discovered under one `portal_uid`; zero
  companies → empty completed run; distinct-slug dedup.
- **End-to-end (Ashby, M4):** aggregator listing whose `apply_url` is an Ashby
  board → detection registers the company → an Ashby discovery run ingests that
  company's board → jobs normalized + queued for dedup.

---

## Milestones (small, sequenced packages)

Each milestone is independently testable and committable.

### M0 — Company dedup Phase 1 (prerequisite)
Execute the existing approved plan
(`docs/superpowers/plans/2026-06-21-company-dedup.md`): `CompanyResolver`,
`Company.match_key`/`domain`, `company_identity.py` + `ATS_DOMAIN_DENYLIST`.
**AC:** that plan's acceptance criteria; migration `0007` applies.

### M1 — ATS registry
`ats_registry.py` (`AtsSystem`, `ATS_REGISTRY` with Ashby, Lever, Greenhouse
entries, `match_ats`); refactor `ATS_DOMAIN_DENYLIST` to derive from it.
**AC:** registry table tests pass; denylist parity + all dedup-Phase-1 denylist
tests still pass; `match_ats` returns the right `(system, slug)` for sample
Ashby/Lever/Greenhouse posting URLs and `None` for aggregator/employer URLs.

### M2 — Company ATS columns + migration
Add `Company.ats_portal`/`ats_slug` (non-unique composite index); migration
`0008_company_ats_fields` (columns + index, no backfill).
**AC:** columns present; migration up/down applies cleanly; `companies` row
count unchanged; a company can be assigned + queried by `(ats_portal, ats_slug)`.

### M3 — ATS detection stage
`detection_fields.py`; `AtsDetectionService`; new `skipped` status; wire into
`normalize_listing_callable` before the pipeline, with the ATS-portal guard.
**AC:** every decision branch tested (§Testing); a skipped job has status
`skipped`, no `JobVersion`, no `DedupJob`; an ATS-system portal's jobs never
skip; non-ATS jobs normalize exactly as before (no regression in existing
normalization tests).

### M4 — Ashby board expansion (vertical slice)
`AtsTemplateConfig` + `PortalConfig.ats` + `{site}` validation +
`materialize_ats_portal`; ATS branch in `DiscoveryRunService`; add the Ashby
templated portal to `portals.yml` (incl. its `normalization` field map).
**AC:** with two companies registered to `ashby`, a discovery run produces
per-company boards under one `IngestionPortal`; zero companies → empty completed
run; end-to-end detection→registration→Ashby-ingestion proven in an integration
test; existing portals unaffected.

### M5 — Lever, then Greenhouse
Add Lever templated portal (reuses M4 machinery, UUID ids). Add Greenhouse
templated portal **plus** `namespace_external_id` for per-board numeric ids.
**AC:** Lever board expansion works end-to-end; Greenhouse boards for two
companies with colliding numeric ids coexist under one `portal_uid` without ref
collisions.

### M6 — Future (out of scope here)
Migrate single-company ATS portals to templated form; mark redirect listings to
skip re-fetch; add further ATS systems (Workable, SmartRecruiters templated, …).

---

## Risks & edge cases

- **Missing company name pre-LLM.** If `company_name` is blank but an ATS link
  is found, the slug supplies the company identity (`resolve(name or slug)`).
- **Self-skip on ATS boards.** Prevented by the `is_ats_portal` guard; without
  it every ATS-board posting (whose apply_url is that same ATS) would be skipped.
- **Duplicate companies sharing a slug.** Tolerated (non-unique index);
  discovery dedups slugs so a board is scraped once per `(system, slug)`.
- **Slug injection.** `match_ats` only accepts `[^/?#]+`; `materialize_ats_portal`
  re-asserts URL-safety before substitution.
- **Scheduler cadence.** An ATS full run with zero companies still completes,
  flipping the portal to the incremental cadence; incremental re-sweeps the
  growing company set, which is the desired steady state.
