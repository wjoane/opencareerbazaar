# Ingestion package

> **Status: implementation complete (M1–M12 shipped, 2026-05-14 → 2026-05-15).**
> See the component README for milestone-by-milestone iteration notes:
> [`docs/components/ingestion/README.md`](../../docs/components/ingestion/README.md).

Reusable crawl, scrape, raw-artifact, mapping, and hashing logic for job source ingestion.

This package should not know about FastAPI routes, Celery task decorators, SQLAlchemy sessions, or
deployment settings. The API application owns those integrations and injects repositories, clocks,
HTTP clients, and artifact stores into package services.

## Responsibilities

- Validate `portals.yml` with Pydantic contracts.
- Discover listing links through full and incremental portal scans.
- Canonicalize listing URLs and deduplicate by configured external ID or canonical URL.
- Scrape listing pages through JSON API, HTML, or Playwright driver interfaces.
- Extract source-specific raw JSON using configured mappings or selectors.
- Compute stable content hashes for rescrape change detection.
- Store raw artifact envelopes through an injected storage interface.
- Emit normalizer job contracts without implementing normalization.

## Non-responsibilities

- FastAPI request handlers.
- Celery scheduling and task registration.
- Database session lifecycle.
- Canonical relational job normalization.
- Deduplication between different portals.
- LLM calls.

## Design principles

- Keep package code independent from FastAPI route handlers and worker task decorators.
- Expose small service interfaces with Pydantic input and output contracts.
- Add unit tests before connecting package code to background workers.
- Do not call external systems directly from deep utility functions. Inject clients instead.
- Keep drivers deterministic where possible; isolate Playwright-specific behavior behind one driver.
- Treat raw scraped data as source-specific evidence, not as the canonical job schema.

## Internal layout (current)

```text
src/jobfitengine_ingestion/
  __init__.py            # public surface
  config.py              # portals.yml schemas + loader (env-var refs)
  contracts.py           # DiscoveredListing, ScrapeListingJob, RawScrapeResult, RawSnapshot
  urls.py                # URL resolution and canonicalization
  hashing.py             # canonical-JSON SHA-256 hashing
  mapping.py             # restricted JSON path + field-map helpers
  http.py                # HttpClient protocol + httpx adapter + FakeHttpClient
  pipeline.py            # IngestionPipeline (discovery -> scrape -> store)
  discovery/
    service.py           # DiscoveryService (full + incremental)
    pagination.py        # PageParamStrategy + NextLinkStrategy
    listing_browser.py   # ListingPageBrowser + Playwright impl (click pagination)
  scrapers/
    base.py
    json_api.py
    html.py              # BeautifulSoup-based; CSS + JSON-LD field specs
    playwright_driver.py # JS-rendering driver via Playwright
    page_fetcher.py      # PageFetcher protocol + PlaywrightPageFetcher
    rss_feed.py          # parses an RSS feed, selects <item> by external_id
    registry.py          # default_registry: json_api, html, playwright, rss_feed
  storage/
    artifacts.py         # RawArtifactStore protocol
    filesystem.py        # FilesystemArtifactStore
    s3.py                # S3ArtifactStore (AWS S3 / MinIO)
tests/
  conftest.py
  fixtures/              # recorded Lever- and Ashby-shaped board responses
  test_portal_config.py
  test_url_canonicalization.py
  test_content_hashing.py
  test_mapping.py
  test_json_discovery.py
  test_json_scraper.py
  test_html_discovery.py
  test_html_scraper.py
  test_filesystem_store.py
  test_pipeline_lever_fixture.py
  test_pipeline_ashby_fixture.py
```

## Drivers

| Driver       | Fetch method                | When to use                                                              |
|--------------|-----------------------------|--------------------------------------------------------------------------|
| `json_api`   | `httpx.get` + JSON decode   | The portal exposes a public JSON API.                                    |
| `html`       | `httpx.get` + BeautifulSoup | Static or server-rendered HTML; supports JSON-LD.                        |
| `playwright` | Headless Chromium           | Pages whose listings or content are only present after JS.               |
| `rss_feed`   | `httpx.get` + `lxml-xml`    | The whole posting list (with content) ships inside an RSS feed; the driver finds the matching `<item>` by `external_id` and reuses the cached feed across listings — one HTTP request scrapes the whole portal. |

The `playwright` driver is an **optional extra**. Install it with:

```bash
pip install jobfitengine-ingestion[playwright]
playwright install chromium
```

A single Chromium context is reused for the whole portal run; the
pipeline closes it via `driver.close()` in a `try/finally` so the
browser shuts down even on errors.

**Discovery and scraping pick their drivers independently.** A portal
can use Playwright to crawl a JS-rendered index and the plain `html`
driver to scrape (statically-rendered) detail pages — useful when only
the listing index needs JS rendering and you want to keep per-page
fetches fast. The browser-driven discovery path supports both
`click_button` pagination (clicks an element; handles AJAX-append by
waiting for the match count to grow) and ordinary URL-based pagination
through the same tab.

## Field-map shapes by driver

| Spec form                                                          | Used by                                       |
|--------------------------------------------------------------------|-----------------------------------------------|
| `"path.to.value"` (restricted JSON path)                           | `json_api`                                    |
| `{ literal: <value> }`                                             | `json_api`, `html`, `playwright`, `rss_feed`  |
| `{ selector: "<css>", value: text \| html \| attr:<name> }`        | `html`, `playwright`, `rss_feed`              |
| `{ json_ld: { type: <schema_type>, path: "<json path>" } }`        | `html`, `playwright`                          |

The `html`, `playwright`, and `rss_feed` drivers share the same
CSS-selector field-extraction logic — only the source bytes differ
(httpx-fetched HTML, Playwright-rendered HTML, or a parsed RSS `<item>`
Tag). All three reject plain path-string specs at scrape time so
misconfigurations surface immediately rather than silently emitting
`null` values.

## Portal configuration

All supported `portals.yml` fields, modes (JSON / HTML / sitemap XML),
pagination strategies (`page_param`, `next_link`, `click_button`),
browser-driven discovery, and the artifact-envelope shape are documented
in detail at:

* **[`config/portals-yml-reference.md`](../../config/portals-yml-reference.md)** —
  field-by-field reference with worked examples per driver (also documents
  the per-portal `normalization:` block consumed by the normalization
  component).
* [`config/portals.example.yml`](../../config/portals.example.yml) —
  seven live portals (Lever, Ashby, RealWorkFromAnywhere, Workew,
  Actiris, WeWorkRemotely, Remotive) demonstrating every supported pattern.

## Artifact stores

Two `RawArtifactStore` implementations ship:

| Store                    | When to use                                           |
|--------------------------|-------------------------------------------------------|
| `FilesystemArtifactStore`| Local development, CLI demo, single-machine runs.     |
| `S3ArtifactStore`        | Production / shared infra (AWS S3 or MinIO).          |

The S3 store is keyed at
`s3://{bucket}/{prefix}/{portal_id}/{yyyy}/{mm}/{dd}/{external_id}/{snapshot_id}.json`
and returns prefix-relative `storage_key` values that match the
filesystem store — switching backends does not rewrite recorded keys.
`boto3` is an **optional extra**:

```bash
pip install jobfitengine-ingestion[s3]
```

Callers can also inject any duck-typed S3 client implementing the
`S3Client` protocol; that is what the unit tests do, so neither `boto3`
nor `moto` is a test-time dependency.

`PolicyHttpClient` enforces the documented per-portal rate limit
(`rate_limit.requests_per_minute`) and `CRAWLER_RESPECT_ROBOTS_TXT`
(env-var default `true`). The `IngestionPipeline` wraps the injected
`HttpClient` with this policy for every portal run — both discovery
and scrape fetches.

## Test strategy

Package tests use the bundled `FakeHttpClient` and a temporary filesystem
artifact store. They never contact real career portals, Redis, PostgreSQL,
MinIO, or LLM providers. The CLI demo at
[`scripts/run_ingestion_demo.py`](../../scripts/run_ingestion_demo.py) is
the manual end-to-end check against the enabled live portals in
`config/portals.example.yml`.

See [`docs/components/ingestion/README.md`](../../docs/components/ingestion/README.md) for the
component concept and implementation plan.
