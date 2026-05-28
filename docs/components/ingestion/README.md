# Job ingestion

> **Status: implementation complete (M1–M12 shipped, 2026-05-14 → 2026-05-15).**
> The component is live: discovery, scraping, raw artifact storage,
> Postgres state, Celery wiring, MinIO storage, Playwright support, and
> the crawler safety policy are all merged. See the iteration-by-iteration
> notes in the [Status](#status) section and the
> [Implementation history](#implementation-history) table.
>
> Downstream consumer: the implemented [normalization component](../normalization/README.md),
> which drains `normalizer_jobs`.

## Role

Collect job ads from administrator-configured career portals, discover active listing URLs,
scrape each listing into a raw source-specific artifact, and queue downstream normalization.

This component stops at raw ingestion. Canonical relational job records, deduplication,
semantic indexing, and matching remain separate components.

## Boundary

```text
portals.yml
  -> portal config validation
  -> scheduled full or incremental discovery run
  -> scrape job queue
  -> scraper driver
  -> raw artifact store and ingestion metadata
  -> normalizer_jobs outbox
```

The reusable crawl, scrape, mapping, hashing, and storage interfaces live in
`packages/ingestion`. FastAPI/Celery scheduling, worker tasks, database sessions, and
object-storage clients live in `apps/api`.

## Portal Configuration

Administrators define portals in `portals.yml`. The real file is mounted
into the API and worker containers through a `PORTALS_CONFIG_PATH`
setting. A checked-in
[`config/portals.example.yml`](../../../config/portals.example.yml)
documents the supported shape without storing secrets and is the demo
config used by both the dev-stack demo
([`apps/api/app/scripts/ingest_demo.py`](../../../apps/api/app/scripts/ingest_demo.py),
the target behind `make ingest-demo`) and the filesystem-only iteration
script
([`scripts/run_ingestion_demo.py`](../../../scripts/run_ingestion_demo.py),
behind `make ingest-files-demo`).

Secrets must not be written directly into `portals.yml`. Use environment
variable references such as `${ACME_TOKEN}` or the `auth.token_env`
shortcut.

The canonical, field-by-field reference lives at
**[`config/portals-yml-reference.md`](../../../config/portals-yml-reference.md)**
(covers ingestion **and** the per-portal `normalization:` block). Skim
the sketch below for orientation, then jump to the reference for every
supported key, allowed value, and worked example.

```yaml
version: 1
portals:
  - id: <slug>
    name: <human-readable name>
    enabled: true
    base_url: https://careers.example.com
    default_driver: html               # json_api | html | playwright
    request:
      user_agent: "${CRAWLER_USER_AGENT}"
      headers: { Accept-Language: en }
      auth: { type: bearer_env, token_env: ACME_TOKEN }  # optional
    rate_limit:
      requests_per_minute: 30
      concurrency: 1
    discovery:
      full:
        start_urls: ["/jobs"]
        # Pick ONE of these modes:
        listing_links: { selector: "a.job-card", external_id_pattern: "..." }   # HTML
        # OR:
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "url"                                                  # JSON
        pagination: { strategy: page_param, url_template: "/page/{page}", max_pages: 20 }
        browser: { wait_for_selector: "a.job-card", wait_until: domcontentloaded } # JS-rendered indexes
        max_listings: 100
      incremental:
        interval_minutes: 15
        start_urls: ["/jobs?sort=created_desc"]
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "url"
        stop_when_seen: true
    scraping:
      driver: html
      detail_url_template: "/jobs/{external_id}"
      fields:
        title: { selector: "h1", value: text }
        company: { json_ld: { type: JobPosting, path: "hiringOrganization.name" } }
        description_html: { selector: "#job-description", value: html }
```

The implemented driver matrix:

| Driver       | Fetch                       | Field-spec shapes supported                              |
|--------------|-----------------------------|----------------------------------------------------------|
| `json_api`   | `httpx.get` + JSON decode   | path string, `literal`                                   |
| `html`       | `httpx.get` + BS4           | `literal`, `selector/value`, `json_ld`                   |
| `playwright` | Headless Chromium           | `literal`, `selector/value`, `json_ld`                   |
| `rss_feed`   | `httpx.get` + `lxml-xml`    | `literal`, `selector/value` (CSS against `<item>`)        |

Discovery picks its driver independently of scraping: a portal can boot
Playwright to walk a JS-rendered listings index and still scrape each
detail page with the plain httpx-based `html` driver; or it can use the
`rss_items` discovery mode to walk a feed and then fetch each listing's
linked detail page with `json_api` / `html` / `playwright`. See the
[reference](../../../config/portals-yml-reference.md#discovery-vs-scraping-drivers) for
the worked examples.

## Discovery Modes

Full scan:

- Starts at each configured `discovery.full.start_urls` entry.
- Follows configured pagination (`page_param`, `next_link`, or
  `click_button`) until `max_pages`, `stop_when_empty`, an HTTP error,
  or the strategy returns no further pages.
- Records every discovered listing URL and external ID in the in-memory
  `DiscoveryRun` returned by the service.
- Deduplicates by `external_id` across all start_urls and pages.
- The API service persists one `source_listing_refs` row per listing,
  records scrape metadata, and tracks listings that disappear between runs.

Incremental scan:

- Same shape as a full scan, but typically points at a sort-by-newest
  endpoint and stops on the first previously-seen `external_id` when
  `stop_when_seen` is true.
- Designed to run much more often than the full scan.

Both scan modes emit the same `DiscoveredListing` contract:

```text
portal_id
listing_url
canonical_url
external_id
source_page_url
posted_at        (when the source provides a date)
discovered_at
run_id
```

URLs are canonicalised before deduplication by resolving relative links,
lowercasing the scheme/host, stripping known tracking parameters
(`utm_*`, `gclid`, `fbclid`, `_ga`, `ref*`, ...), and sorting remaining
query parameters. The configured `external_id` (regex named-group on
the canonical URL, or a JSON path on the source) is the deduplication
key.

## Scraping

Scraping is idempotent. The package creates in-memory `ScrapeListingJob` values for each discovered listing; the API/Celery service currently runs full or incremental portal scans in one task, persists scrape metadata, and catches per-listing failures inside the run. A per-listing Celery task remains deferred until finer retry control is needed.

Driver hierarchy (as implemented in `packages/ingestion/src/jobfitengine_ingestion/scrapers/`):

```text
BaseScraperDriver                              # base.py
  - builds requests from portal config
  - applies retry / rate-limit envelope
  - close() lifecycle hook (called by the pipeline)
  - returns a raw scrape result envelope

JsonApiScraperDriver(BaseScraperDriver)        # json_api.py
  - fetches JSON with httpx
  - extracts via a restricted JSON path syntax (or detail_select)

HtmlScraperDriver(BaseScraperDriver)           # html.py
  - fetches HTML with httpx + BeautifulSoup/lxml
  - extracts via CSS selectors, schema.org JSON-LD, or literals

PlaywrightScraperDriver(BaseScraperDriver)     # playwright_driver.py
  - renders pages with headless Chromium (one context per portal run)
  - reuses the html driver's field-extraction logic
  - close() shuts the browser down
```

Driver field-spec compatibility is summarised in
[`packages/ingestion/README.md`](../../../packages/ingestion/README.md);
the full per-key reference is in
[`config/portals-yml-reference.md`](../../../config/portals-yml-reference.md).

The raw scrape result should remain source-specific. It is not the canonical job schema.

Artifact envelope (as actually produced):

```json
{
  "schema_version": 1,
  "portal_id": "acme",
  "listing_url": "https://careers.example.com/jobs/123",
  "canonical_url": "https://careers.example.com/jobs/123",
  "external_id": "123",
  "driver": "html",
  "fetched_at": "2026-05-15T12:00:00Z",
  "http": {
    "status_code": 200,
    "final_url": "https://careers.example.com/jobs/123"
  },
  "content_hash": "sha256:...",
  "raw": {
    "title": "Senior Backend Engineer",
    "company": "Acme",
    "description_html": "<section>...</section>"
  },
  "source_trace": {
    "paths": {
      "title": "css:h1#text",
      "company": "<literal>",
      "description_html": "ld+json:type=JobPosting#description"
    },
    "partial": false
  }
}
```

`source_trace.paths` records, per output field, *how* that value was
obtained (`css:<selector>#<value mode>`, `ld+json:type=<type>#<path>`,
`<literal>`, or the raw JSON path). `partial: true` flags artifacts
where one or more required fields resolved to `null`.

## Storage

**Today (shipped):** raw artifacts are written through the
`RawArtifactStore` protocol. Two implementations ship:

- `FilesystemArtifactStore` (default for the CLI demo) writes per-snapshot
  JSON envelopes under:

  ```text
  {root}/{portal_id}/{yyyy}/{mm}/{dd}/{external_id}/{snapshot_id}.json
  ```

  The CLI demo defaults `{root}` to `data/raw/ingestion/`.

- `S3ArtifactStore` writes the same JSON envelopes to S3 / MinIO under:

  ```text
  s3://{bucket}/{prefix}/{portal_id}/{yyyy}/{mm}/{dd}/{external_id}/{snapshot_id}.json
  ```

  `boto3` is an optional extra (`pip install jobfitengine-ingestion[s3]`);
  callers can also inject any duck-typed client matching the `S3Client`
  protocol, which is what the unit tests use. The returned
  `RawSnapshot.storage_key` is *prefix-relative* — the same shape both
  backends emit — so a portal's recorded keys remain valid across a
  filesystem → S3 swap.

**Today (shipped, Postgres state):** the six ingestion-state tables ship
as SQLAlchemy 2 models under `apps/api/app/models/ingestion.py` and are
created by the Alembic baseline migration
`0001_ingestion_state`:

- `ingestion_portals`: validated portal identity + last config hash.
- `ingestion_runs`: full / incremental / rescrape run lifecycle with
  status state machine and per-run counts.
- `source_listing_refs`: one row per portal + canonical URL / external
  ID, including first seen, last seen, last scraped, active status, and
  latest content hash. Unique constraints on `(portal, external_id)`
  and `(portal, canonical_url)` enforce the deduplication contract.
- `scrape_jobs`: idempotent scrape queue metadata + retry state. Unique
  on `(run, source_listing_ref)`.
- `raw_listing_snapshots`: artifact key + content hash + driver +
  HTTP status + `source_trace` JSON. Indexed by content hash to support
  rescrape change detection.
- `normalizer_jobs` (outbox table): queued work for the downstream
  normalization worker.

Alembic is wired through `apps/api/alembic.ini` + `alembic/env.py`,
which reads `app.core.config.settings.database_url` so migrations
target the same database as the API and Celery workers. `make
db-migrate` and `make db-revision msg='...'` already work inside the
dev compose stack.

## Rescraping and Version Detection

The rescrape service re-fetches active listings on a configured interval or when a full scan
marks a listing as still present but stale.

Flow:

1. Load the current `source_listing_refs` row and latest `raw_listing_snapshots` metadata.
2. Scrape the listing using its configured driver.
3. Canonicalize the extracted raw payload and compute a SHA-256 content hash.
4. If the hash is unchanged, update `last_checked_at` and do not queue normalization.
5. If the hash changed, store a new raw snapshot, update the listing ref, and queue a normalizer job.
6. If the listing returns 404, 410, or a configured closed-job selector, mark it as
   `possibly_inactive` first and confirm through a later full scan or retry before making it inactive.

Hashing should ignore volatile HTTP metadata and timestamps. It should operate on the canonical
raw payload that would be passed to the normalizer.

## Worker Tasks

Celery tasks live in `apps/api/app/workers/ingestion_tasks.py` and
are thin wrappers around :class:`app.services.ingestion.IngestionService`:

- `dispatch_due_portal_scans`: scheduler tick (Celery beat, every 60s
  by default) that creates due full or incremental scan jobs based on
  `portals.yml` and persisted run state. Idempotent — running runs
  in `ingestion_runs.status='running'` are skipped, so duplicate
  ticks do not double-schedule.
- `run_portal_full_scan(portal_id)`: discovers every active listing
  and scrapes each. Persists the run + listing refs + snapshots +
  normalizer jobs in the ingestion-state tables.
- `run_portal_incremental_scan(portal_id)`: same shape as the full
  scan but discovery uses the configured `incremental` stage and
  stops on the first previously-seen `external_id` when configured.
- `rescrape_listing(listing_ref_id, portal_id)`: refreshes one known
  listing, compares the SHA-256 content hash against
  `source_listing_refs.latest_content_hash`, writes a new
  `raw_listing_snapshots` row and a `normalizer_jobs` row only on
  change; otherwise just bumps `last_checked_at`.

All tasks have `autoretry_for=(Exception,)` with exponential backoff
and `max_retries=3`. The business logic lives in
`apps/api/app/services/ingestion/service.py`; the package-level
`IngestionPipeline` remains SQLAlchemy-free.

The README originally also named `scrape_listing(scrape_job_id)` for
per-listing retry; that hook is deferred until the production
deployment needs it — the current full/incremental tasks scrape every
discovered listing in a single Celery task and the pipeline already
catches per-listing failures, so a single bad listing does not blow
up the run.

## Observability and Safety

- Log portal ID, run ID, listing ref ID, scrape job ID, and correlation ID.
- Do not log raw scraped descriptions, auth headers, tokens, or full response bodies.
- Respect configured rate limits and `CRAWLER_RESPECT_ROBOTS_TXT`.
- Record retryable versus terminal failures.
- Keep external calls behind injected clients so tests can use fake portals.
- Treat the portal configuration as an input contract validated by Pydantic.

## Status

Iteration 1 (2026-05-14) shipped the package-level vertical slice:
portal config loader, JSON API discovery + scraper drivers, filesystem
artifact store, and the in-process `IngestionPipeline`. Lever and Ashby
configs ship in `config/portals.example.yml`; the filesystem-only iteration
script lives at `scripts/run_ingestion_demo.py` (`make ingest-files-demo`)
and writes envelopes under `data/raw/ingestion/`. Postgres state, Celery
wiring, MinIO storage, HTML + Playwright drivers, and rescrape detection
are deferred.

Iteration 2 (2026-05-14) added the `HtmlScraperDriver` plus an HTML
discovery mode. The driver fetches one URL per listing with `httpx`
(plain GET, configurable `User-Agent` / headers) and extracts fields via
CSS selectors, schema.org `JobPosting` JSON-LD blobs, or literal
constants. Discovery deduplicates by `external_id`. Two HTML portals
ship in the example config: `realworkfromanywhere.com` and `workew.com`.
HTML pagination, Playwright, Postgres state, Celery wiring, and MinIO
storage remain deferred.

Iteration 3 (2026-05-14) added pagination to discovery. The
`discovery.{full,incremental}.pagination` block supports two strategies:
`page_param` (URL template such as `/page/{page}`) and `next_link` (CSS
selector following a next-page anchor). Both honour `max_pages`,
`stop_when_empty` (no-new-listings semantics), and `stop_when_seen` on
incremental scans. Pagination is now enabled on the two HTML portals;
`realworkfromanywhere.com` jumps from 73 to ~275 unique listings per
run. WordPress boards whose "pagination" silently repeats the index
(workew) terminate cleanly after a single duplicate page.

Iteration 4 (2026-05-15) added the `PlaywrightScraperDriver` for
JS-rendered pages, plus the supporting infrastructure: a `PageFetcher`
protocol (httpx-style envelope returned from a headless Chromium), a
single-browser-per-portal lifecycle with `driver.close()` called in a
`try/finally`, sitemap-style XML discovery (`listing_links` now accepts
`parser: xml` and `href_source: text`), and a `max_listings` cap on the
discovery stage for capping expensive runs. Playwright ships as an
**optional package extra** (`pip install -e ".[playwright]" && playwright
install chromium`).

Iteration 5 (2026-05-15) extended Playwright support to **discovery**.
A new `ListingPageBrowser` keeps the same tab alive across navigations
and clicks, so SPAs whose listings refresh by clicking a "next" button
can be paginated through. The new pagination strategy `click_button`
takes a CSS `next_selector` and a `wait_for_selector` to block until the
new listings render. A `discovery.full.browser` block configures the
browser (wait/timeout knobs); selecting `click_button` auto-routes
through browser-driven discovery. Actiris Brussels is now wired this
way: discovery boots Chromium on the public job-search page and clicks
the page-forward button to walk through results. The shared discovery
+ scraping envelope shape is unchanged.

Iteration 6 (2026-05-15) generalised `click_button` to handle
"load more"-style append pagination. The implementation now scrolls the
target into view before clicking and, when the URL doesn't change, waits
for the count of `wait_for_selector` matches to grow above the pre-click
value (with `networkidle` as a fallback). Workew is reconfigured to use
this: discovery boots Playwright on the homepage and clicks
`a.load_more_jobs` to append batches of listings, while per-listing
scraping continues to use the plain httpx-based `html` driver. The split
exercises the design assumption that discovery and scraping pick their
drivers independently.

Iteration 7 (2026-05-15) added RSS feed support — both as a discovery
mode (`rss_items`, sibling to `listing_links`) and as a new scraper
driver (`rss_feed`). The scraper mirrors `json_api` + `detail_select`:
one feed fetch returns every listing, and the driver locates the
matching `<item>` by `external_id`. The shared per-pipeline fetch cache
means a portal with 100 listings still issues exactly one HTTP request
in total. Two portals ship in the example config — `weworkremotely`
(97 listings/run) and `remotive` (21 listings/run) — both using
`rss_items` discovery + `rss_feed` scraping. The reference also
documents the "RSS discovery + html/playwright/json_api scraper" combo
for feeds that only carry summaries.

Iteration 8 (2026-05-15) added the `S3ArtifactStore`, a second
`RawArtifactStore` implementation that writes the same JSON envelopes
the filesystem store does, but to AWS S3 or MinIO at
`s3://{bucket}/{prefix}/{portal_id}/{yyyy}/{mm}/{dd}/{external_id}/{snapshot_id}.json`.
The returned `storage_key` is prefix-relative, matching the filesystem
store, so callers can move portals between backends without rewriting
recorded keys. `boto3` is an **optional package extra**
(`pip install jobfitengine-ingestion[s3]`); the package itself never
imports it. Callers can also inject any duck-typed client satisfying the
`S3Client` protocol — the unit tests do exactly this, avoiding `boto3`
and `moto` as test-time dependencies.

Iteration 9 (2026-05-15) bootstrapped Postgres state for ingestion.
Six SQLAlchemy 2 models — `IngestionPortal`, `IngestionRun`,
`SourceListingRef`, `ScrapeJob`, `RawListingSnapshot`, `NormalizerJob`
— live under `apps/api/app/models/ingestion.py` and are created by the
baseline Alembic migration `0001_ingestion_state`. Alembic is wired
through `apps/api/alembic.ini` + `alembic/env.py`, which reads
`settings.database_url` so migrations target the same DB the API and
Celery workers do. The DB session module is lazy (`get_engine()`,
`get_session_factory()`), so importing `app.db` neither opens a
connection nor requires the production driver — unit tests against
SQLite, Alembic offline mode, and `--help` invocations all work
without a live Postgres. The shipped tests apply the migration to a
file-backed SQLite database and round-trip every model through a
session. The package-level `IngestionPipeline` still has zero
SQLAlchemy dependency; persistence is the Celery layer's job (iteration
10).

Iteration 10 (2026-05-15) wired the Celery task surface
(`dispatch_due_portal_scans`, `run_portal_full_scan`,
`run_portal_incremental_scan`, `rescrape_listing`) and the service
layer that backs them. `app.services.ingestion.IngestionService` wraps
`IngestionPipeline` with SQLAlchemy persistence: on every full /
incremental run it upserts the portal + listing refs, writes one
`raw_listing_snapshots` row per scrape, and enqueues a
`normalizer_jobs` row only when the content hash changes. Rescrape is
hash-based — same hash bumps `last_checked_at`, different hash writes
a new snapshot and enqueues normalization. Celery beat runs the
dispatcher every 60s; the dispatcher is idempotent (consults
persisted run state) so duplicate ticks are safe. Tasks reload
`portals.yml` on every invocation so config changes propagate without
worker restarts. `tests/test_ingestion_service.py` covers the
full → unchanged-rerun → changed-rerun → rescrape → schedule loop
against in-memory SQLite + `FilesystemArtifactStore` +
`FakeHttpClient`.

Iteration 11 (2026-05-15) added the end-to-end integration test
suite at `tests/integration/test_ingestion_e2e.py`. The tests run
against the real Postgres + MinIO services in the dev compose stack
(`make dev-up && make test-integration`), apply the Alembic
migrations programmatically, drive the `IngestionService` through a
`FakeHttpClient` so real career portals are never touched, and verify
both the persisted state (portals / runs / listings / snapshots /
normalizer jobs in Postgres) *and* the artifacts (objects in
MinIO). A second test invokes the `run_portal_full_scan` Celery task
via its underlying Python callable, exercising the task → service →
pipeline chain without a live broker. The suite skips cleanly when
`INGESTION_INTEGRATION_TEST=1` is not set or when the required
services are unreachable, so plain `pytest tests/integration/` is
safe outside Docker.

## Implementation history

Status as of 2026-05-15: **all 12 steps complete**. See the iteration-by-iteration notes in the [Status](#status) section above for what each iteration added.

| Step | What                                                                                              | Status |
|------|---------------------------------------------------------------------------------------------------|--------|
| 1    | `config/portals.example.yml`, `PORTALS_CONFIG_PATH`, Pydantic portal config models                | done   |
| 2    | Package contracts (`PortalConfig`, `DiscoveredListing`, `ScrapeListingJob`, `RawScrapeResult`, `RawSnapshot`) | done   |
| 3    | URL canonicalisation, content hashing, restricted JSON path / field-map helpers + tests           | done   |
| 4    | HTML discovery (CSS selectors + sitemap XML + pagination strategies)                              | done   |
| 5    | JSON API discovery (`items_path`, `external_id_path`, etc.)                                       | done   |
| 6    | `BaseScraperDriver`, `JsonApiScraperDriver`, `HtmlScraperDriver`, `PlaywrightScraperDriver`, `RssFeedScraperDriver` | done   |
| 7a   | Filesystem `RawArtifactStore` + protocol                                                          | done   |
| 7b   | MinIO/S3 `RawArtifactStore`                                                                       | done   |
| 8    | PostgreSQL models + Alembic migrations for ingestion state                                        | done   |
| 9    | Celery tasks (dispatch / full / incremental / rescrape; scraping runs inside full/incremental tasks) | done   |
| 10   | End-to-end integration test wired through Docker compose services                                  | done   |
| 11   | Playwright driver — both scraping and browser-driven discovery (`click_button` + `load_more`)     | done   |
| 12   | Crawler safety policy: `rate_limit.requests_per_minute` pacing + `CRAWLER_RESPECT_ROBOTS_TXT`     | done   |

## File Placement (current)

```text
packages/ingestion/
  src/jobfitengine_ingestion/
    __init__.py
    config.py              # portal config Pydantic + loader
    contracts.py
    urls.py
    hashing.py
    mapping.py
    http.py                # HttpClient protocol + httpx + fake
    pipeline.py            # IngestionPipeline
    discovery/
      service.py
      pagination.py        # page_param + next_link strategies
      listing_browser.py   # Playwright-backed browser for click_button
    scrapers/
      base.py
      json_api.py
      html.py
      playwright_driver.py
      page_fetcher.py
      rss_feed.py
      registry.py
    storage/
      artifacts.py         # RawArtifactStore protocol
      filesystem.py
  tests/
    conftest.py
    fixtures/
    test_*.py              # tests across config, urls, hashing, mapping,
                            # discovery, scrapers, pagination, stores, and
                            # pipeline fixtures
```

Operational glue:

```text
apps/api/
  alembic.ini                              # Alembic config
  alembic/
    env.py                                 # reads settings.database_url
    script.py.mako                         # migration template
    versions/
      0001_ingestion_state.py              # baseline: six ingestion tables
  app/
    core/config.py                         # PORTALS_CONFIG_PATH + S3/Celery settings
    db/
      __init__.py
      base.py                              # DeclarativeBase
      session.py                           # lazy engine + SessionLocal + get_session
    models/
      __init__.py                          # imports register Base.metadata
      ingestion.py                         # six SQLAlchemy 2 models
    workers/
      ingestion_tasks.py
  tests/
    test_ingestion_models.py               # migration + model unit tests
```

Demo + reference:

```text
config/portals.example.yml
config/portals-yml-reference.md
apps/api/app/scripts/ingest_demo.py    # Postgres + MinIO/S3 demo (`make ingest-demo`)
scripts/run_ingestion_demo.py          # filesystem-only iteration demo (`make ingest-files-demo`)
```

The dev-stack demo (`make ingest-demo`) runs inside the api container,
writes raw artifacts to MinIO/S3 through the production-wired
`IngestionService`, and persists ingestion runs, listing refs, snapshots,
and `normalizer_jobs` outbox rows in Postgres.

The filesystem-only iteration script (`make ingest-files-demo`) runs on
the host Python, contacts the live portals, and produces JSON envelopes
under `data/raw/ingestion/`. It's useful when iterating on a portal
config or scraper driver without spinning up Docker.

## Definition of Done

- Portal config is validated before any scan starts.
- Full and incremental discovery are idempotent and covered by deterministic tests.
- Scrape jobs are deduplicated by portal and canonical listing identity.
- Raw artifacts are stored separately from normalized job records.
- Content hash comparison prevents duplicate raw snapshots and queues normalization only on changes.
- Database migrations are included for ingestion state.
- No real external career portal is contacted by unit tests.
- Public configuration, failure modes, and operational limits are documented.
