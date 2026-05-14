# Ingestion package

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

## Planned internal layout

```text
src/jobfitengine_ingestion/
  __init__.py
  config.py              # portals.yml schemas and loader
  contracts.py           # discovery, scrape, snapshot, and normalizer job contracts
  urls.py                # URL resolution and canonicalization
  hashing.py             # canonical JSON hashing for rescrape detection
  mapping.py             # restricted JSON path and selector mapping helpers
  discovery/
    service.py           # full and incremental discovery orchestration
    pagination.py        # next-link, page-param, and cursor strategies
  scrapers/
    base.py
    html.py
    json_api.py
    playwright.py
    registry.py
  storage/
    artifacts.py         # RawArtifactStore protocol
    filesystem.py        # test/local implementation
    s3.py                # MinIO/S3 implementation
  repositories.py        # protocols implemented by apps/api persistence adapters
tests/
  test_portal_config.py
  test_url_canonicalization.py
  test_content_hashing.py
  test_html_discovery.py
  test_json_discovery.py
  test_scraper_mapping.py
  test_rescrape_detection.py
```

## Test strategy

Package tests should use fake HTTP clients and filesystem artifact storage. They must not contact
real career portals, Redis, PostgreSQL, MinIO, or LLM providers. API-level integration tests can
exercise Redis, PostgreSQL, and MinIO through Docker once the worker wiring exists.

See [`docs/components/ingestion/README.md`](../../docs/components/ingestion/README.md) for the
component concept and implementation plan.
