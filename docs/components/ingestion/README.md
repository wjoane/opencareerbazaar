# Job ingestion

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
  -> normalizer job queue
```

The reusable crawl, scrape, mapping, hashing, and storage interfaces live in
`packages/ingestion`. FastAPI/Celery scheduling, worker tasks, database sessions, and
object-storage clients live in `apps/api`.

## Portal Configuration

Administrators define portals in `portals.yml`. The real file should be mounted into the
API, worker, and scheduler containers through a `PORTALS_CONFIG_PATH` setting. A checked-in
`config/portals.example.yml` should document the supported shape without storing secrets.

Secrets must not be written directly into `portals.yml`. Use environment variable
references such as `token_env: ACME_CAREERS_TOKEN`.

Example shape:

```yaml
version: 1
portals:
  - id: acme
    name: Acme Careers
    enabled: true
    base_url: https://careers.example.com
    default_driver: html
    request:
      user_agent: "${CRAWLER_USER_AGENT}"
      headers:
        Accept-Language: en
      auth:
        type: bearer_env
        token_env: ACME_CAREERS_TOKEN
    rate_limit:
      requests_per_minute: 30
      concurrency: 1
    discovery:
      full:
        schedule:
          local_time: "02:30"
          timezone: Europe/Berlin
        start_urls:
          - /jobs
        pagination:
          strategy: next_link
          next_selector: a[rel="next"]
          max_pages: 100
      incremental:
        interval_minutes: 15
        start_urls:
          - /jobs?sort=created_desc
        stop_when_seen: true
      listing_links:
        selector: a.job-card
        href_attribute: href
        external_id_attribute: data-job-id
    scraping:
      driver: html
      selectors:
        title:
          selector: h1
          value: text
        company:
          selector: "[data-company]"
          value: text
        description_html:
          selector: "#job-description"
          value: html
```

The first implementation should support a conservative subset:

- HTML discovery with CSS selectors and `next_link` pagination.
- JSON API discovery with configured item and link paths.
- HTML and JSON scraping.
- Playwright scraping behind the same interface, added after the HTTP-only paths are stable.

## Discovery Modes

Full scan:

- Starts at each configured `discovery.full.start_urls` entry.
- Follows configured pagination until no next page, max pages, or retry limit.
- Records every discovered listing URL and external ID in an ingestion run.
- Enqueues a scrape job for every listing that is new, stale, or explicitly due for rescrape.
- Updates listing status after the run finishes. Missing listings should move to a
  `missing_from_full_scan` state first and only become inactive after a confirmation or grace
  period, so one broken scan does not expire good jobs.

Incremental scan:

- Starts from pages sorted by newest listing first.
- Enqueues scrape jobs for unknown listings.
- Stops when it reaches an already-seen external ID or canonical URL, unless the portal config
  disables `stop_when_seen`.
- Runs much more frequently than the full scan and should be cheap enough to retry.

Both scan modes emit the same `DiscoveredListing` contract:

```text
portal_id
listing_url
external_id
source_page_url
discovered_at
run_id
sort_key or posted_at when available
```

URLs should be canonicalized before deduplication by resolving relative links and removing
known tracking parameters. Prefer a configured `external_id` when the portal exposes one.

## Scraping

Scraping is job based and idempotent. Discovery services enqueue `ScrapeListingJob` records;
Celery workers execute them one at a time per portal by using queue concurrency, portal locks,
or per-portal rate-limit state.

Driver hierarchy:

```text
BaseScraperDriver
  - builds requests from portal config
  - applies timeout, retry, rate-limit, and correlation-id behavior
  - returns a raw scrape result envelope

JsonApiScraperDriver
  - fetches JSON with httpx
  - extracts configured fields using a restricted, tested path syntax

HtmlScraperDriver
  - fetches HTML with httpx
  - extracts configured fields with BeautifulSoup/lxml CSS selectors

PlaywrightScraperDriver
  - renders JavaScript-heavy pages
  - uses the same output contract as the HTTP drivers

Portal-specific drivers
  - extend one abstract driver only when a portal needs custom auth, pagination, or parsing
```

The raw scrape result should remain source-specific. It is not the canonical job schema.

Recommended artifact envelope:

```json
{
  "schema_version": 1,
  "portal_id": "acme",
  "listing_url": "https://careers.example.com/jobs/123",
  "external_id": "123",
  "driver": "html",
  "fetched_at": "2026-05-14T12:00:00Z",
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
    "selectors": {
      "title": "h1",
      "description_html": "#job-description"
    }
  }
}
```

## Storage

Use PostgreSQL for ingestion state and MinIO/S3 for raw artifacts.

Suggested metadata tables:

- `ingestion_portals`: validated portal identity and last config hash.
- `ingestion_runs`: full, incremental, and rescrape run lifecycle.
- `source_listing_refs`: one row per portal listing URL or external ID, including first seen,
  last seen, last scraped, active status, and latest content hash.
- `scrape_jobs`: idempotent scrape queue metadata and retry state.
- `raw_listing_snapshots`: artifact key, content hash, fetched time, driver, and source listing
  reference.
- `normalizer_jobs` or an outbox table: queued work for the future normalizer service.

Raw artifacts should be written to the existing raw bucket, for example:

```text
s3://jobfitengine-raw/ingestion/{portal_id}/{yyyy}/{mm}/{dd}/{listing_ref_id}/{snapshot_id}.json
```

A filesystem-backed `RawArtifactStore` is useful for unit tests, but production-like local
development should use MinIO because it is already part of the stack.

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

Initial Celery task surface:

- `app.workers.tasks.dispatch_due_portal_scans`: runs every minute and creates due full or
  incremental scan jobs based on `portals.yml` and persisted run state.
- `app.workers.tasks.run_portal_full_scan(portal_id, run_id)`: discovers all active listing links.
- `app.workers.tasks.run_portal_incremental_scan(portal_id, run_id)`: discovers newest listing links.
- `app.workers.tasks.scrape_listing(scrape_job_id)`: fetches one listing, stores the raw artifact,
  and queues normalization when needed.
- `app.workers.tasks.rescrape_listing(listing_ref_id)`: refreshes one known listing and compares hashes.

Worker tasks should be thin orchestration wrappers. Business logic belongs in
`packages/ingestion` service classes with injected repositories, HTTP clients, clocks, and artifact
stores.

## Observability and Safety

- Log portal ID, run ID, listing ref ID, scrape job ID, and correlation ID.
- Do not log raw scraped descriptions, auth headers, tokens, or full response bodies.
- Respect configured rate limits and `CRAWLER_RESPECT_ROBOTS_TXT`.
- Record retryable versus terminal failures.
- Keep external calls behind injected clients so tests can use fake portals.
- Treat the portal configuration as an input contract validated by Pydantic.

## Implementation Plan

1. Add `config/portals.example.yml`, `PORTALS_CONFIG_PATH`, and Pydantic portal config models.
2. Add package-level contracts: `PortalConfig`, `DiscoveryRun`, `DiscoveredListing`,
   `ScrapeListingJob`, `RawScrapeResult`, and `RawSnapshot`.
3. Implement URL canonicalization, content hashing, and selector/path mapping helpers with unit tests.
4. Implement HTML discovery with pagination and incremental stop behavior using fake HTTP responses.
5. Implement JSON API discovery using the same discovery service contract.
6. Implement `BaseScraperDriver`, `HtmlScraperDriver`, and `JsonApiScraperDriver`.
7. Add raw artifact storage interfaces plus filesystem fake and MinIO/S3 implementation.
8. Add PostgreSQL models and Alembic migrations for ingestion run, listing ref, job, and snapshot metadata.
9. Wire Celery tasks for dispatch, full scan, incremental scan, scraping, and rescraping.
10. Add a fake portal integration test that verifies discovery -> scrape -> raw artifact -> normalizer
    outbox without calling real career sites.
11. Add Playwright driver support only after the HTTP-only path is covered by tests.

## File Placement

Reusable package code:

```text
packages/ingestion/src/jobfitengine_ingestion/
  config.py
  contracts.py
  discovery/
  scrapers/
  storage/
  hashing.py
  mapping.py
  urls.py
```

API and worker integration:

```text
apps/api/app/core/config.py
apps/api/app/db/
apps/api/app/workers/tasks.py
apps/api/app/workers/ingestion_tasks.py
apps/api/alembic/versions/
config/portals.example.yml
```

Tests:

```text
packages/ingestion/tests/
  test_portal_config.py
  test_url_canonicalization.py
  test_content_hashing.py
  test_html_discovery.py
  test_json_discovery.py
  test_scraper_mapping.py
  test_rescrape_detection.py

apps/api/tests/workers/
  test_ingestion_tasks.py

tests/integration/
  test_ingestion_pipeline.py
```

The current API test configuration should be updated when implementation starts so package tests
under `packages/ingestion/tests` are executed by `make test-api`.

## Definition of Done

- Portal config is validated before any scan starts.
- Full and incremental discovery are idempotent and covered by deterministic tests.
- Scrape jobs are deduplicated by portal and canonical listing identity.
- Raw artifacts are stored separately from normalized job records.
- Content hash comparison prevents duplicate raw snapshots and queues normalization only on changes.
- Database migrations are included for ingestion state.
- No real external career portal is contacted by unit tests.
- Public configuration, failure modes, and operational limits are documented.
