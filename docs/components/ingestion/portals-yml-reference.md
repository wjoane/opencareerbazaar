# `portals.yml` reference

The ingestion component is driven entirely by a YAML document describing
each portal it should crawl. The path is set by the `PORTALS_CONFIG_PATH`
setting; it defaults to `config/portals.yml`, which is gitignored and
absent until an operator authors it (the Celery beat dispatcher no-ops
on the missing file rather than crawling the example portals every tick).

This document is the canonical reference for every supported field.
Examples are pulled from
[`config/portals.example.yml`](../../../config/portals.example.yml),
which is also the live demo config used by
[`scripts/run_ingestion_demo.py`](../../../scripts/run_ingestion_demo.py).

> **Validation:** the loader (`jobfitengine_ingestion.config`) validates
> the whole document with Pydantic v2 (`extra: forbid`). Unknown keys
> raise. Missing required fields raise. Validation runs before any
> network IO.

## Top-level shape

```yaml
version: 1                # required; only "1" is currently accepted
portals:                  # required; at least one portal
  - id: <slug>
    name: <human-readable name>
    enabled: <bool>       # default true
    base_url: <https URL>
    default_driver: <driver name>
    request: { ... }       # optional
    rate_limit: { ... }    # optional
    discovery: { ... }     # required
    scraping: { ... }      # required
```

Portal IDs must be unique. Each portal is independent — discovery and
scraping settings are scoped to that portal.

## Environment variable substitution

Any string value (in `request`, `default_driver`, headers, etc.) can
embed `${VAR}` placeholders. The loader substitutes them against the OS
environment at load time. Missing variables raise immediately:

```yaml
request:
  user_agent: "${CRAWLER_USER_AGENT}"
  headers:
    Authorization: "Bearer ${ACME_TOKEN}"
```

**Secrets must never be written directly into `portals.yml`.** Use env
variable references and supply the actual secrets via a `.env` file,
secret manager, or the `auth.token_env` shortcut described below.

## Portal fields

### `id` *(string, required)*

Stable, short identifier used for storage paths
(`data/raw/ingestion/{id}/...`), logs, run IDs, and CLI selection
(`--portal <id>`). Must be unique across the document.

### `name` *(string, required)*

Human-readable label shown in logs and the future admin UI.

### `enabled` *(bool, default `true`)*

When `false`, the portal is parsed and validated but skipped at run
time. Useful for staging new portals or disabling a flaky source.

### `base_url` *(URL, required)*

All `start_urls` and `detail_url_template` values are resolved against
this prefix. URLs that begin with `http://` or `https://` are used as-is.

### `default_driver` *(string, required)*

Driver used by `scraping` when its own `driver` is omitted (currently
both must be set; this is a forward-looking field). Allowed values match
the registry: `json_api`, `html`, `playwright`.

### `request` *(optional)*

| Field        | Type                | Default | Notes                                           |
|--------------|---------------------|---------|-------------------------------------------------|
| `user_agent` | string              | none    | Applied to every outbound HTTP request.         |
| `headers`    | `dict[str, str]`    | `{}`    | Additional headers per request.                 |
| `auth.type`  | `"bearer_env"`      | —       | Only `bearer_env` is implemented today.         |
| `auth.token_env` | env var name    | —       | Token read from the env at request time, sent as `Authorization: Bearer <token>`. |

### `rate_limit` *(optional)*

| Field                | Type | Default | Notes                                                    |
|----------------------|------|---------|----------------------------------------------------------|
| `requests_per_minute`| int  | `60`    | Enforced by `PolicyHttpClient` (see `crawler_policy.py`): a monotonic-clock throttle paces consecutive outbound requests for the portal, including Playwright `page.goto` / `click_next` pre-navigation. Combined with `respect_robots_txt`, this is what makes the crawler portal-citizen-safe. |
| `concurrency`        | int  | `1`     | Reserved for future per-portal worker fan-out; today the pipeline scrapes serially per portal, so only `1` is meaningful. Set both fields explicitly so config remains forward-compatible. |

## `discovery`

```yaml
discovery:
  full:        { ... }   # full scan stage (optional but recommended)
  incremental: { ... }   # incremental scan stage (optional)
```

At least one of `full` or `incremental` must be present. Both share the
same shape (`DiscoveryStage`) described below.

### `discovery.{full,incremental}` — `DiscoveryStage`

The stage validates that **exactly one** of three modes is configured:

* **JSON mode:** set `items_path` + `external_id_path` + `listing_url_path`.
* **HTML mode:** set `listing_links` (also handles XML sitemaps).
* **RSS mode:** set `rss_items` — parses each `start_url` as an RSS feed
  and yields one listing per `<item>` element.

When `pagination.strategy` is `click_button`, browser-driven discovery
is implied even if `browser` is omitted (the loader injects defaults).

```yaml
full:
  start_urls: [<path>, ...]            # required; resolved against base_url

  # --- JSON mode ---
  items_path: "$"                       # default "$" (root). Restricted JSON path.
  external_id_path: "id"                # required in JSON mode
  listing_url_path: "hostedUrl"         # required in JSON mode
  posted_at_path: "createdAt"           # optional; parsed as ISO-8601 or epoch ms

  # --- HTML mode ---
  listing_links:
    selector: "a.job-card"              # CSS selector for the element(s)
    href_source: attribute               # "attribute" (default) | "text"
    href_attribute: "href"               # used when href_source = attribute
    external_id_pattern: "/jobs/(?P<id>[^/?#]+)"   # optional; regex with named group `id`
    parser: html                         # "html" (default) | "xml" (for sitemaps)

  # --- RSS mode ---
  rss_items:
    items_selector: "item"               # default "item"
    link_selector: "link"                # default "link"
    link_value: text                     # "text" (default) | "attr:<name>" (atom)
    external_id_selector: "guid"         # optional; defaults to link_selector
    external_id_value: text
    external_id_pattern: "-(?P<id>\\d+)$"   # optional; regex with named group `id`
    posted_at_selector: "pubDate"        # optional; parsed as RFC 2822 / ISO-8601

  # --- common ---
  pagination: { ... }                    # see below
  browser: { ... }                       # see below — JS-rendered indexes
  interval_minutes: 60                   # advisory; the scheduler will read this later
  stop_when_seen: true                   # incremental scans halt on a known external_id
  max_listings: 50                       # cap total emitted listings (any mode)
```

#### `listing_links` modes

| Source                | Selector example                | `parser` | `href_source` | `external_id_pattern`                |
|-----------------------|---------------------------------|----------|---------------|---------------------------------------|
| Static HTML anchors   | `a.job-card`                    | `html`   | `attribute`   | `/jobs/(?P<id>[^/?#]+)`              |
| Sitemap (`<loc>` text)| `url > loc`                     | `xml`    | `text`        | `reference=(?P<id>\d+)`              |
| JS-rendered listings  | `a[href*='detail-offer']`       | `html`   | `attribute`   | `reference=(?P<id>\d+)`              |

When `external_id_pattern` is omitted, the last non-empty path segment
of the canonicalised URL is used.

#### `rss_items` notes

bs4 parses the feed with `lxml-xml` and **strips XML namespaces** when
matching CSS selectors. That means `<dc:creator>` is reachable as
`creator`, `<content:encoded>` as `encoded`, etc. — write selectors
without namespace prefixes.

When discovery and the `rss_feed` scraper both run on the same portal,
make sure their `external_id` schemes agree: the same `id_pattern`
applied to the same element. The example portals do this by repeating
the pattern in both blocks; a future iteration could share the value
via YAML anchors.

#### `pagination`

```yaml
pagination:
  strategy: page_param | next_link | click_button
  max_pages: 5            # cap pages per start_url (inclusive of start_url)
  stop_when_empty: true   # halt when a page contributes no NEW listings

  # page_param fields
  url_template: "/page/{page}"   # required; {page} (or {cursor}) is substituted
  start_page: 2                  # first generated page; page 1 = start_url
  step: 1

  # next_link fields
  next_selector: "a[rel='next']"
  href_attribute: "href"

  # click_button fields (browser-driven discovery only)
  next_selector: "button:has(i.icon-angleRight)"
  wait_for_selector: "a.job-card"   # blocks until count > pre-click count
```

Pagination halts whenever any of these fire:

1. `max_pages` reached for the current `start_url`.
2. The strategy returns `None`.
3. The next page returns an HTTP 4xx or 5xx.
4. `stop_when_empty` and the page contributed zero new listings
   (after canonical-URL + `external_id` dedup).
5. `stop_when_seen` (incremental only) and a previously-seen
   `external_id` appears on the page.
6. (`click_button` only) the target element is missing or `disabled`.

#### `browser`

Routes discovery through a headless Chromium (Playwright). The same tab
is kept alive across navigations and clicks, so AJAX-append patterns
work.

```yaml
browser:
  wait_for_selector: "a.job-card"   # block until listings render
  wait_until: domcontentloaded       # "load" | "domcontentloaded" | "networkidle"
  navigation_timeout_ms: 30000
```

Setting `pagination.strategy: click_button` implies a `browser` block —
the loader injects defaults if it's omitted.

#### `max_listings`

A hard cap on the total listings emitted by the stage, regardless of
how many pages were walked. Useful for:

- Demos against very large boards.
- Throttling expensive (Playwright) runs.
- Smoke tests in CI.

## `scraping`

```yaml
scraping:
  driver: json_api | html | playwright
  detail_url_template: "/jobs/{external_id}"    # see below
  detail_select: { ... }                         # json_api only; see below
  fields: { ... }                                # required

  # Playwright-specific knobs (ignored by other drivers)
  wait_for_selector: "h1"
  wait_until: domcontentloaded
  navigation_timeout_ms: 30000
  inter_request_delay_ms: 500
```

Validation requires `detail_url_template` OR `detail_select`. Drivers
interpret them differently:

| Driver       | What it does with `detail_url_template`                                       |
|--------------|--------------------------------------------------------------------------------|
| `json_api`   | GETs the URL (`{external_id}` substituted) and runs the field map over the JSON. |
| `html`       | GETs the URL and runs the field map over BS4-parsed HTML.                     |
| `playwright` | Renders the URL and runs the field map over the resulting HTML.               |

### `feed` *(rss_feed only)*

The `rss_feed` driver fetches `detail_url_template` (the feed URL),
parses it as XML, and selects the matching `<item>` by `external_id`.
The whole feed is cached for the run, so all per-listing scrapes share
a single HTTP request.

```yaml
scraping:
  driver: rss_feed
  detail_url_template: "/remote-jobs.rss"   # the feed URL (resolved against base_url)
  feed:
    items_selector: "item"
    id_selector: "link"           # element inside an item carrying the id value
    id_value: text                # "text" (default) or "attr:<name>"
    id_pattern: "/remote-jobs/(?P<id>[^/?#]+)"   # optional; extracts id from the value
```

`fields` accepts the same shapes as the `html`/`playwright` drivers
(CSS selectors against the matched `<item>`, plus `literal`). JSON-LD
specs are accepted syntactically but rarely useful since RSS items don't
embed JSON-LD.

### `detail_select` *(json_api only)*

When a portal returns the full board in one response and has no
per-posting endpoint (e.g., Ashby), `detail_select` picks the matching
posting out of the cached board response:

```yaml
scraping:
  driver: json_api
  detail_url_template: "/posting-api/job-board/ashby?includeCompensation=true"
  detail_select:
    by: external_id          # currently the only mode
    items_path: "jobs"        # path to the array
    id_path: "id"             # path inside each item to compare to external_id
```

### `fields`

Each entry maps an output field name to one of four spec shapes. The
result is the `raw` dict in the stored JSON envelope.

| Spec form                                                          | Used by                          |
|--------------------------------------------------------------------|----------------------------------|
| `"a.b[0].c"` (restricted JSON path)                                | `json_api`                       |
| `{ literal: <value> }`                                             | `json_api`, `html`, `playwright` |
| `{ selector: "<css>", value: text \| html \| attr:<name> }`        | `html`, `playwright`             |
| `{ json_ld: { type: <schema_type>, path: "<json path>" } }`        | `html`, `playwright`             |

#### Restricted JSON path syntax

Used by JSON path strings and the `json_ld.path` value. Supports:

- `$` — the value itself
- `a.b.c` — nested dict access
- `a[0].b` — list index access
- `a.b[2].c[0]` — mixed

Missing paths resolve to `null` rather than raising; the field's value
becomes `null` and `source_trace.partial` flips to `true`.

#### `{selector, value}`

CSS-selector extraction (BS4 + lxml):

```yaml
title:
  selector: "h1"
  value: text          # default
description_html:
  selector: "#description"
  value: html          # element.decode_contents()
apply_url:
  selector: "a.apply-button"
  value: "attr:href"
```

The `html` driver rejects bare path strings (`title: "h1"`) at scrape
time so misconfigured field maps surface as errors instead of silent
nulls.

#### `{json_ld}`

Selects the first `<script type="application/ld+json">` whose top-level
`@type` matches and extracts via the same restricted JSON path syntax:

```yaml
company:
  json_ld: { type: JobPosting, path: "hiringOrganization.name" }
full_schema:
  json_ld: { type: JobPosting, path: "$" }
```

Lists embedded in a single `<script>` are flattened; non-dict entries
and JSON parse failures are skipped silently.

### Playwright-only scraping knobs

| Field                   | Type   | Default          | Notes                                                           |
|-------------------------|--------|------------------|-----------------------------------------------------------------|
| `wait_for_selector`     | string | none             | Block until this CSS selector resolves before extracting.       |
| `wait_until`            | enum   | `networkidle`    | `load` \| `domcontentloaded` \| `networkidle`. Passed to `page.goto`. |
| `navigation_timeout_ms` | int    | `30000`          | Per-page timeout.                                               |
| `inter_request_delay_ms`| int    | `0`              | Sleep this many ms between per-listing fetches.                 |

The `json_api` and `html` drivers ignore these fields.

## Discovery vs. scraping drivers

**Discovery and scraping pick their drivers independently.** A portal
can boot Playwright for the listing index (because it's a JS-rendered
SPA) and still scrape each detail page with the plain httpx-based `html`
driver (because the detail pages are server-rendered). This pattern is
used by both `workew` and `actiris-brussels` in the example config.

| Portal                 | Discovery                          | Scraping     |
|------------------------|------------------------------------|--------------|
| `lever-palantir`       | httpx JSON board                   | `json_api`   |
| `ashby-demo`           | httpx JSON board (detail_select)   | `json_api`   |
| `realworkfromanywhere` | httpx HTML + `/page/N` pagination  | `html`       |
| `workew`               | Playwright + `a.load_more_jobs`    | `html`       |
| `actiris-brussels`     | Playwright + `click_button`        | `html`       |
| `weworkremotely`       | RSS feed (`rss_items`)             | `rss_feed`   |
| `remotive`             | RSS feed (`rss_items`)             | `rss_feed`   |

**`rss_items` discovery + a different scraper:** the discovery mode is
purely about *finding* listing URLs — the scraping driver can be any of
`json_api` / `html` / `playwright` / `rss_feed`. Use `rss_items` to walk
a feed quickly, then point the scraper at each listing's `<link>` URL
with the driver that suits the detail page. The `rss_feed` driver shown
here is the special case where the feed itself already carries enough
content to skip the per-listing fetch.

## Worked examples

### JSON-API portal (Lever)

```yaml
- id: lever-palantir
  name: Lever board (Palantir)
  enabled: true
  base_url: https://api.lever.co
  default_driver: json_api
  request:
    user_agent: "jobfitengine-ingestion/0.1 (+https://jobfitengine.com)"
  rate_limit: { requests_per_minute: 30, concurrency: 1 }
  discovery:
    full:
      start_urls: ["/v0/postings/palantir?mode=json"]
      items_path: "$"
      external_id_path: "id"
      listing_url_path: "hostedUrl"
      posted_at_path: "createdAt"
  scraping:
    driver: json_api
    detail_url_template: "/v0/postings/palantir/{external_id}?mode=json"
    fields:
      title: "text"
      company: { literal: "Palantir" }
      description_html: "description"
      apply_url: "applyUrl"
      posted_at: "createdAt"
```

### HTML + `page_param` pagination (Real Work From Anywhere)

```yaml
discovery:
  full:
    start_urls: ["/"]
    listing_links:
      selector: "a[href^='/jobs/']"
      external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
    pagination:
      strategy: page_param
      url_template: "/page/{page}"
      start_page: 2
      max_pages: 20
      stop_when_empty: true
scraping:
  driver: html
  detail_url_template: "/jobs/{external_id}"
  fields:
    title: { selector: "h1", value: text }
    description_html: { json_ld: { type: JobPosting, path: "description" } }
    posted_at:        { json_ld: { type: JobPosting, path: "datePosted" } }
```

### Playwright discovery + httpx scraping (Workew, "load more" pattern)

```yaml
discovery:
  full:
    start_urls: ["/"]
    listing_links:
      selector: "a[href*='workew.com/job/']"
      external_id_pattern: "/job/(?P<id>[^/?#]+)"
    browser:
      wait_for_selector: "a.load_more_jobs"
      wait_until: networkidle
    pagination:
      strategy: click_button
      next_selector: "a.load_more_jobs"
      wait_for_selector: "a[href*='workew.com/job/']"   # count-grew signal
      max_pages: 5
      stop_when_empty: true
    max_listings: 60
scraping:
  driver: html        # detail pages are static — plain httpx is enough
  detail_url_template: "/job/{external_id}/"
  fields:
    title:   { selector: "h1.page-title", value: text }
    company: { json_ld: { type: JobPosting, path: "hiringOrganization.name" } }
```

### Sitemap-style discovery

```yaml
discovery:
  full:
    start_urls: ["/sitemapoffers-fr.xml"]
    listing_links:
      selector: "url > loc"
      href_source: text
      parser: xml
      external_id_pattern: "reference=(?P<id>\\d+)"
    max_listings: 25
```

### RSS feed (single fetch, content lives in the feed)

```yaml
discovery:
  full:
    start_urls: ["/remote-jobs.rss"]
    rss_items:
      items_selector: "item"
      link_selector: "link"
      external_id_pattern: "/remote-jobs/(?P<id>[^/?#]+)"
      posted_at_selector: "pubDate"
scraping:
  driver: rss_feed
  detail_url_template: "/remote-jobs.rss"   # reused via the shared fetch cache
  feed:
    items_selector: "item"
    id_selector: "link"
    id_pattern: "/remote-jobs/(?P<id>[^/?#]+)"
  fields:
    title:            { selector: "title", value: text }
    description_html: { selector: "description", value: text }
    posted_at:        { selector: "pubDate", value: text }
    category:         { selector: "category", value: text }
    region:           { selector: "region", value: text }
    source:           { literal: "weworkremotely.com" }
```

### RSS discovery + a different scraper

```yaml
discovery:
  full:
    start_urls: ["/jobs.rss"]
    rss_items:
      items_selector: "item"
      external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
scraping:
  # Feed only lists titles + links; the rich job ad is on the linked page.
  driver: html
  detail_url_template: "/jobs/{external_id}"   # follow the link with httpx
  fields:
    title: { selector: "h1", value: text }
    description_html: { json_ld: { type: JobPosting, path: "description" } }
```

## Raw artifact envelope

Every successful scrape produces a JSON envelope written under
`data/raw/ingestion/{portal_id}/{yyyy}/{mm}/{dd}/{external_id}/{snapshot_id}.json`:

```json
{
  "schema_version": 1,
  "portal_id": "lever-palantir",
  "listing_url": "https://jobs.lever.co/palantir/abc-123",
  "canonical_url": "https://jobs.lever.co/palantir/abc-123",
  "external_id": "abc-123",
  "driver": "json_api",
  "fetched_at": "2026-05-15T09:10:09Z",
  "http": { "status_code": 200, "final_url": "https://..." },
  "content_hash": "sha256:6f8f634f15db7...",
  "raw": { "title": "...", "company": "...", "...": "..." },
  "source_trace": {
    "paths": { "title": "text", "company": "<literal>", "description_html": "ld+json:type=JobPosting#description" },
    "partial": false
  }
}
```

`content_hash` is a deterministic SHA-256 over the canonical JSON
representation of `raw` — used by the rescraper (deferred) to detect
real content changes.

## See also

- [`packages/ingestion/README.md`](../../../packages/ingestion/README.md) — package internals and driver/spec tables.
- [`docs/components/ingestion/README.md`](README.md) — component role, boundaries, deferred items.
- [`scripts/run_ingestion_demo.py`](../../../scripts/run_ingestion_demo.py) — the live CLI driver for this config.
