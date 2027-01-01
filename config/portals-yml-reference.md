# `portals.yml` reference

The ingestion **and** normalization components are driven entirely by a
YAML document describing each portal the system should crawl. The path
is set by the `PORTALS_CONFIG_PATH` setting; it defaults to
`config/portals.yml`, which is gitignored and absent until an operator
authors it (the Celery beat dispatcher no-ops on the missing file rather
than crawling the example portals every tick).

This document is the canonical reference for every supported field.
Examples are pulled from
[`portals.example.yml`](portals.example.yml), which is also the live demo
config used by [`scripts/run_ingestion_demo.py`](../scripts/run_ingestion_demo.py)
and [`scripts/run_normalization_demo.py`](../scripts/run_normalization_demo.py).

> **Validation:** the ingestion loader (`opencareerbazaar_ingestion.config`)
> validates every portal entry with Pydantic v2 (`extra: forbid`). The
> normalization loader (`opencareerbazaar_normalization.config`) does the
> same for the optional `normalization:` block on each portal. Unknown
> keys raise. Missing required fields raise. Validation runs before any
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
    request: { ... }        # optional
    rate_limit: { ... }     # optional
    ats: { ... }            # optional (ATS template, M13)
    discovery: { ... }      # required (ingestion)
    scraping: { ... }       # required (ingestion)
    normalization: { ... }  # optional (normalization)
    enhancement: { ... }    # optional (AI gap filling)
```

Portal IDs must be unique. Each portal is independent — discovery,
scraping, and normalization settings are scoped to that portal.

Portals without a `normalization:` block are still ingested; the
normalizer simply skips them. This makes it safe to land a new portal in
two phases (scrape first, normalize later).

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
| `concurrency`        | int  | `1`     | How many of the portal's remote scrape jobs may be in progress at once. A batch of several jobs reserves a cooldown of one request spacing per job, so `requests_per_minute` still sets the average rate. All shipped portals use `1`. |

### `ats` *(optional)*

Marks the portal as an **ATS template**: instead of crawling one fixed board,
it is expanded once per company registered with the named applicant-tracking
system. A template carries the literal token `{site}` in its `base_url`,
`start_urls`, `detail_url_template`, and/or pagination `url_template`; at
discovery time the ingestion producer substitutes each registered company's
slug for `{site}` and runs the resulting concrete portal. Validation rejects an
`ats` portal that has no `{site}` placeholder in any of those positions.

```yaml
ats:
  system: greenhouse     # one of the registry-backed systems (table below)
```

| Field    | Type   | Notes                                                        |
|----------|--------|--------------------------------------------------------------|
| `system` | string | A registry-backed ATS system id (see the supported set below). |

**Supported systems.** The single source of truth is `ATS_REGISTRY` in
[`packages/deduplication/src/opencareerbazaar_deduplication/ats_registry.py`](../packages/deduplication/src/opencareerbazaar_deduplication/ats_registry.py).
The same registry both *detects* a company's ATS from a posting URL (so the
company is registered with `ats_portal` + `ats_slug`) and *templates* its
board, so the two can never drift:

| `system`          | Posting host(s)            | `{site}` is the…        | Example template URL                                     |
|-------------------|----------------------------|-------------------------|----------------------------------------------------------|
| `ashby`           | `jobs.ashbyhq.com`         | board path segment      | `/posting-api/job-board/{site}?includeCompensation=true` |
| `lever`           | `jobs.lever.co`            | board path segment      | `/v0/postings/{site}?mode=json`                          |
| `greenhouse`      | `boards.greenhouse.io`     | board path segment      | `/v1/boards/{site}/jobs?content=true`                    |
| `smartrecruiters` | `jobs.smartrecruiters.com` | company identifier path | `/v1/companies/{site}/postings`                          |
| `recruitee`       | `{slug}.recruitee.com`     | tenant **subdomain**    | base_url `https://{site}.recruitee.com`                  |
| `workable`        | `apply.workable.com`       | account path segment    | `/api/v1/widget/accounts/{site}?details=true`            |

A company only gets a template run once it is registered with that system,
which happens automatically when the `AtsDetectionService` matches one of these
posting hosts on a job scraped from *any* portal. The scraped copy is kept until
the board is **verified**: `companies.ats_verified_at` is set when a scan of the
board returns listings, and cleared when a full scan finds none or cannot reach
it. Once verified, further copies are skipped, because the job arrives from the
company's own board. An unreachable board is logged and does not stop the scan
of the other companies. A company holds one board: a job that links to a
different board than the registered one is not skipped, and that second board is
not registered. An enabled `ats` template
with no registered companies is a clean no-op (the run completes having
discovered zero listings).

**External-id namespacing.** Some systems' per-posting ids are unique only
within one board/account — Greenhouse numeric ids, Recruitee offer slugs, and
Workable shortcodes. For those, discovery prefixes the stored `external_id`
with the company slug (e.g. `acme:123`) so two companies' colliding ids stay
distinct under the single ATS portal. Ashby/Lever ids and SmartRecruiters
posting UUIDs are globally unique and are stored unprefixed.

The materialized portal clears `ats` (so it is never re-expanded) and its
`company` field is conventionally `{ literal: "{site}" }`. The slug is only a
placeholder for the raw record: every scrape job stores its board in
`scrape_jobs.ats_slug`, and normalization attributes the job to the company
registered with that board.

## `discovery`

One `discovery:` block drives **both** a full sweep and an incremental
poll of the same portal — there is no separate `full`/`incremental`
config anymore. The mode-dependent behavior is hardcoded in
`DiscoveryService`, not configured per portal:

| Behavior                          | Full run                          | Incremental run                        |
|------------------------------------|------------------------------------|------------------------------------------|
| Stop on a previously-seen `external_id` | never                         | always                                    |
| `pagination.max_pages`             | ignored — paginates until empty   | enforced as a cap                         |
| `max_listings`                     | ignored — no cap                  | enforced as a cap                         |
| Stop when a page yields zero new listings | always (not configurable)  | always (not configurable)                 |

A full run therefore always discovers every listing on the board with
no restrictions; an incremental run is the one that can be bounded for
cost/latency via `pagination.max_pages` and `max_listings`. Demo scripts
(`ingest_demo.py` and friends) always run in incremental mode for this
reason — a full sweep against a real board has no built-in ceiling.

### `discovery` — `DiscoveryStage`

The stage validates that **exactly one** of three modes is configured:

* **JSON mode:** set `items_path` + `external_id_path` + `listing_url_path`.
* **HTML mode:** set `listing_links` (also handles XML sitemaps).
* **RSS mode:** set `rss_items` — parses each `start_url` as an RSS feed
  and yields one listing per `<item>` element.

When `pagination.strategy` is `click_button`, browser-driven discovery
is implied even if `browser` is omitted (the loader injects defaults).

```yaml
discovery:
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
    link_template: "/job/{link}"         # optional; builds the page URL when the
                                         # link element only holds an id

  # --- common ---
  pagination: { ... }                    # see below
  browser: { ... }                       # see below — JS-rendered indexes
  interval_minutes: 60                   # advisory; the scheduler will read this later
  max_listings: 50                       # cap emitted listings — incremental runs only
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
                           # — enforced for incremental runs only; a full
                           # run always ignores this and paginates until
                           # a page contributes no new listings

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

1. `max_pages` reached for the current `start_url` — **incremental runs
   only**; a full run ignores this.
2. The strategy returns `None`.
3. The next page returns an HTTP 4xx or 5xx.
4. The page contributed zero new listings (after canonical-URL +
   `external_id` dedup) — always enforced, not configurable.
5. Incremental runs only: a previously-seen `external_id` appears on
   the page. This ends the current `start_url`; the next one is still read.
6. (`click_button` only) the target element is missing or `disabled`.

When no `start_url` can be loaded, the run is stored as `failed` instead of
`completed` with zero listings.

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

A hard cap on the total listings emitted by an **incremental** run,
regardless of how many pages were walked. A full run always ignores
this and discovers everything. Useful for:

- Demos against very large boards.
- Throttling expensive (Playwright) incremental polls.
- Smoke tests in CI.

## `scraping`

```yaml
scraping:
  driver: json_api | html | playwright
  input: remote | feed_split               # default: remote; see below
  detail_url_template: "/jobs/{external_id}"    # see below
  detail_select: { ... }                         # json_api only; see below
  fields: { ... }                                # required

  # Playwright-specific knobs (ignored by other drivers)
  wait_for_selector: "h1"
  wait_until: domcontentloaded
  navigation_timeout_ms: 30000
  inter_request_delay_ms: 500
```

- `input` (`remote` | `feed_split`, default `remote`): how discovery materializes
  scrape jobs. `remote` enqueues each listing's own detail URL for the scraper to
  fetch. `feed_split` fetches the feed once, splits it into per-listing parts in the
  spool, and enqueues one part-backed job per listing (no repeated portal hits for
  detail fetches). `feed_split` requires `detail_select` (json_api) or `feed` (rss_feed).

Validation requires `detail_url_template` OR `detail_select`. Drivers
interpret them differently:

| Driver       | What it does with `detail_url_template`                                       |
|--------------|--------------------------------------------------------------------------------|
| `json_api`   | GETs the URL (`{external_id}` substituted) and runs the field map over the JSON. |
| `html`       | GETs the URL and runs the field map over BS4-parsed HTML.                     |
| `playwright` | Renders the URL and runs the field map over the resulting HTML.               |

### `enrich_url_template` *(json_api with `feed_split` only)*

For sources whose list has most fields but not the full text. Each listing's
detail URL (`{external_id}` substituted) is fetched as JSON and is available to
`fields` under `detail`, for example `description_html: detail.text`. This costs
one request per listing. An HTTP error fails the scrape job, so it is retried.

```yaml
scraping:
  driver: json_api
  input: feed_split
  enrich_url_template: "/v2/joblisting?jobId={external_id}"
```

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

When a portal returns full job records in a board/search response and has
no per-posting endpoint (e.g., Ashby), `detail_select` picks the matching
posting out of the cached response. For paginated JSON discovery, the
scraper uses the listing's `source_page_url` first, so page 2 and page 3
records are selected from their own cached responses instead of from page
1. If no source-page cache entry is available (for example, a manual
rescrape), the scraper falls back to the first cached response or refetches
the first `discovery.start_urls` entry.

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

Each entry maps an output field name to one of five spec shapes. The
result is the `raw` dict in the stored JSON envelope.

| Spec form                                                          | Used by                          |
|--------------------------------------------------------------------|----------------------------------|
| `"a.b[0].c"` (restricted JSON path)                                | `json_api`                       |
| `{ literal: <value> }`                                             | `json_api`, `html`, `playwright` |
| `{ selector: "<css>", value: text \| html \| attr:<name> }`        | `html`, `playwright`             |
| `{ json_ld: { type: <schema_type>, path: "<json path>" } }`        | `html`, `playwright`             |
| `{ join: [<spec>, ...], separator: "", each: "<json path>" }`      | all; `each` only `json_api`      |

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

#### `{join}`

Joins several specs into one string. Missing and blank parts are left out, and
the result is `null` when nothing is left. With `each`, the specs are read from
every item of that list. Joins can be nested:

```yaml
location:
  join: [city, state, country]
  separator: ", "
description_html:
  join:
    - description
    - each: lists
      join: [text, content]
```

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

## `normalization`

The optional `normalization:` block tells the normalization component
how to map the per-portal `raw` envelope produced by `scraping:` into
canonical `NormalizedJobVersion` records.

The whole block is validated by
`opencareerbazaar_normalization.config.FieldMappingConfig` (Pydantic v2,
`extra: forbid`). Portals without a `normalization:` block are silently
skipped by the normalizer.

```yaml
normalization:
  fields:                              # required
    <target_field>:                    # e.g. title, company_name, …
      - strategy: <strategy_name>
        path: <restricted JSON path>   # required by most strategies
        pattern: "<regex>"             # required by `regex`
        value: <any>                   # `literal`, `heuristic`, `css_selector`
        mapping:                       # inline enum table; canonicalizes this field
          <source string>: <canonical value>
        prompt_key: <prompt id>          # required by `llm`
        timeout_seconds: 10.0            # optional `llm` per-call timeout override
      - strategy: <fallback strategy>  # tried only if the previous failed
        ...
```

Each entry in `fields` is an **ordered fallback list**: the pipeline
tries each strategy in order and stops on the first one that returns a
value. A field that fails every strategy ends up in
`extraction_errors[]` and flips `partial=true` on the output.

### Strategies

| `strategy`         | Required spec keys      | What it does                                                                                                                            |
|--------------------|-------------------------|------------------------------------------------------------------------------------------------------------------------------------------|
| `jsonpath`         | `path`                  | Restricted dot-path lookup rooted at the envelope. `raw.title` → `envelope["raw"]["title"]`. Missing → strategy fails.                  |
| `regex`            | `path`, `pattern`       | `re.search` of `pattern` against the string at `path`. Returns group 1 if any, otherwise the full match. Non-string `path` → fails.     |
| `html_to_markdown` | `path`                  | Sanitizes HTML at `path` (drops `<script>/<style>/<iframe>` subtrees + bleach allow-list), then converts to markdown via `markdownify`. |
| `css_selector`     | `path`, `value`         | `value` is `"<css selector>#<mode>"` where mode is `text`, `html`, `attr:<name>`, or `texts` (list).                                    |
| `enum_mapping`     | `path`, `mapping`       | Reads the string at `path`, looks it up in the strategy's inline `mapping:` table. Case-insensitive exact first, then Levenshtein-distance fuzzy (see [`mapping`](#mapping) below). |
| `literal`          | `value`                 | Returns `value` verbatim. Use for "always full-time" or constant company names.                                                          |
| `heuristic`        | `path`, `value`         | `value` selects a built-in heuristic: `first_email` or `first_url` (matched against the string at `path`).                              |
| `llm`              | `prompt_key`            | Renders the versioned prompt `prompt_key` (from `packages/ai`), resolves its `input_vars` from earlier fields, calls the completion gateway, and stores the raw text. Falls through on blank input, gateway error, or blank response. See [`llm` strategy](#llm-strategy). |

Strategy names are validated against the
`opencareerbazaar_normalization.enums.ExtractionStrategy` StrEnum at load
time. Unknown strategies raise `ConfigValidationError`. The
`jmespath` and `xpath` strategy names are accepted by the schema but no
extractor implements them today.

### `llm` strategy

Calls the LLM completion gateway with a **versioned prompt** and stores the raw
text response. Canonicalize it with a downstream `enum_mapping` step.

This is the **per-field** LLM path: one completion call per field, run *during*
normalization. It is complementary to the bulk [`enhancement`
block](#enhancement-block) (one call filling every still-missing field *after*
normalization) and is best reserved for a field that warrants a dedicated or
fine-tuned model. A field filled here during normalization is no longer a gap,
so the generic enhancement call skips it.

| Key | Required | Meaning |
|---|---|---|
| `prompt_key` | yes | Path of a prompt in `packages/ai/.../prompts/library` (e.g. `normalization/work_from_anywhere`). |
| `timeout_seconds` | no | Per-call timeout override. |

The prompt declares its `input_vars` (e.g. `extracted.description_plain`); each
must be produced by an **earlier** field in the config (the pipeline runs fields
in declaration order). A blank input or any gateway error makes the strategy fall
through. Inline `prompt:` text is no longer supported — prompts are versioned in
`packages/ai`.

Example (work-from-anywhere):

```yaml
description_plain:
  - strategy: html_to_text
    path: raw.description_html
work_from_anywhere_raw:
  - strategy: llm
    prompt_key: normalization/work_from_anywhere
work_from_anywhere:
  - strategy: enum_mapping
    path: extracted.work_from_anywhere_raw
    mapping:
      "No it does not": none
      "Yes unrestricted": unlimited
      "Yes with restrictions": capped
      # "Cannot tell" intentionally unmapped -> NULL
```

### `mapping`

Enum tables are declared **inline** on the strategy that produces the field, via
a `mapping:` key. There is no separate top-level `enum_mappings:` block — supplying
one is a load-time error. Each field has exactly one `mapping:` (one matcher per
field); declaring two on the same field is rejected.

The simplest form is a flat `source → canonical` table. It is an exact-match
shorthand that still inherits the global fuzzy defaults:

```yaml
employment_type:
  - strategy: enum_mapping
    path: raw.employment_type
    mapping:
      Full-time: full_time     # value is the canonical string
      Part-time: part_time
```

`mapping:` is not limited to the `enum_mapping` strategy. On any other strategy
(`regex`, `jsonpath`, …) the table is applied as **post-extraction
canonicalization**: the strategy extracts a raw string, then the matcher maps it
to the canonical value. This is the `extract substring then canonicalize` pattern:

```yaml
employment_type:
  - strategy: regex
    path: raw.body_text
    pattern: "Temps de travail\\s*:\\s*(Temps plein|Temps partiel)"
    mapping:
      Temps plein:   full_time
      Temps partiel: part_time
```

#### Fuzzy matching (global)

Fuzziness is configured **globally**, not per-field or per-key. A `mapping:`
table is a plain `source → canonical` set of entries — there are no `fuzzy:`
knobs inside it, and supplying one (at field or per-key level) is a load-time
validation error.

**Matching algorithm** (`EnumFuzzyMatcher`): case-insensitive exact lookup
first, then a Levenshtein-distance fuzzy pass (`rapidfuzz.distance.
Levenshtein.distance`) gated by `min_length` on the normalized input. The edit
budget and gate come from two global env vars:

- `FUZZY_ENUM_MAX_DIST` (default `1`) — maximum Levenshtein edits; set `0` to
  make enum matching exact-only across the board.
- `FUZZY_MIN_LENGTH` (default `5`) — inputs shorter than this never fuzzy-match
  (exact lookup still applies).

Both are set in `.env` and validated as non-negative integers at startup. See
`.env-example`. (The same `FUZZY_MIN_LENGTH` gate, plus `FUZZY_TITLE_THRESHOLD`,
also governs tier-4 title deduplication.)

Canonical values (the right-hand side) **must** be one of the values listed in
[Canonical enums](#canonical-enums) below — otherwise the persisted
`NormalizedJobVersion` will reject the value at the Pydantic / SQLAlchemy
boundary.

The current MVP only routes `employment_type` and `remote_policy`
through enums on the assembled output. Other enum-mapped fields (e.g.
`contract_term`) are extracted and recorded in `extraction_metadata` but
not yet wired into the canonical record — the design holds the slot.

### Target fields

The list below covers every name the assembly stage of
`NormalizationPipeline` (see `pipeline.py::_assemble`) recognises. Any
target name not listed is still extracted and shows up in
`extraction_metadata.<field>`, but is not assembled into a typed column
on `NormalizedJobVersion`.

| Target field         | Type / shape                       | Notes                                                                                                                                  |
|----------------------|------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------|
| `title`              | string                              | Cleaned via `transformers.string_cleanup` (NFC, invisible chars, collapsed whitespace). Required: a missing title flips the row to `normalization_status=failed`. |
| `company_name`       | string                              | Cleaned. Stored on the `NormalizedCompany` sidecar. The pipeline also accepts the legacy alias `company`.                              |
| `company_logo`       | URL                                 | URL-normalized via `transformers.url_normalize`.                                                                                       |
| `description_html`   | HTML string                         | Automatically routed through `html_to_markdown` to produce `description_markdown`. No need to declare `html_to_markdown` again.        |
| `description_plain`  | string                              | Plain-text description; cleaned.                                                                                                       |
| `apply_url`          | URL                                 | URL-normalized.                                                                                                                        |
| `posted_at`          | datetime                            | Parsed by `normalizers.date`: ISO 8601, RFC 2822, epoch ms (≥12 digits), bare ISO. For `portal_id == "actiris-brussels"` French-locale parsing is enabled. |
| `valid_through`      | datetime                            | Same parser as `posted_at` (no portal locale hint).                                                                                    |
| `primary_location`   | string                              | Fed to `normalizers.location.normalize_locations`. For `portal_id == "actiris-brussels"` a `country_hint="BE"` is supplied.            |
| `employment_type`    | enum value                          | Coerced into `EmploymentType` — the extracted value **must** be one of the canonical strings (use `enum_mapping` to get there).        |
| `remote_policy`      | enum value                          | Coerced into `RemotePolicy` (`remote` / `hybrid` / `onsite`).                                                                          |
| `category`           | string                              | Cleaned, free-form.                                                                                                                    |
| `job_team`           | string                              | Cleaned, free-form.                                                                                                                    |
| `job_department`     | string                              | Cleaned, free-form.                                                                                                                    |
| `skills_raw`         | string                              | Pre-canonicalisation skills text; cleaned. See [Skills](#skills).                                                                     |
| `salary_ashby`       | dict                                | Ashby `compensation` block — the pipeline calls `normalize_salary_from_ashby_compensation` which fills in `salary_*` columns + tiers.  |
| `salary_min_raw`     | string                              | Free-text salary lower bound (regex extractor output). Combined with `salary_max_raw` / portal-specific currency + period hints.       |
| `salary_max_raw`     | string                              | Free-text salary upper bound. Optional; if absent the min is reported alone.                                                           |
| `languages_html`     | HTML string                         | Fed to `normalizers.language.parse_actiris_languages_html` to produce `NormalizedLanguage` rows. (Actiris-shaped block today.)         |
| `contract_term`      | enum (extracted only)               | Recorded in `extraction_metadata`; not yet assembled onto the row.                                                                     |

> The `salary_*_raw` and salary-period hint plumbing is currently
> hard-coded to use `€` + `hourly` for `portal_id == "actiris-brussels"`.
> Other portals using the regex-salary path will land with `salary_currency=None`
> until a follow-up generalises that hint.

### Canonical enums

Canonical values (the right-hand side of every inline `mapping:` entry)
must be drawn from the enums below, which
are the single source of truth for the canonical schema. See
[`packages/normalization/src/opencareerbazaar_normalization/enums.py`](../packages/normalization/src/opencareerbazaar_normalization/enums.py).

| Target field         | Allowed canonical values                                                                                  |
|----------------------|-----------------------------------------------------------------------------------------------------------|
| `employment_type`    | `full_time`, `part_time`, `contract`, `internship`, `temporary`, `freelance`, `volunteer`                |
| `remote_policy`      | `remote`, `hybrid`, `onsite`                                                                              |
| `contract_term`      | `permanent`, `fixed_term`, `temporary`, `seasonal`, `apprenticeship`                                      |
| `seniority`          | `intern`, `junior`, `mid`, `senior`, `lead`, `principal`, `staff`, `director`, `executive`               |
| `wfa_policy`         | `none`, `unlimited`, `capped`                                                                              |
| `visa_sponsorship`   | `offered`, `not_offered`, `case_by_case`                                                                  |
| `salary_period`      | `yearly`, `monthly`, `weekly`, `daily`, `hourly`, `one_time`                                              |
| `education_level`    | `none`, `high_school`, `associate`, `bachelor`, `master`, `phd`                                           |
| `cefr_level`         | `a1`, `a2`, `b1`, `b2`, `c1`, `c2`, `native`                                                              |
| `language_requirement`| `required`, `preferred`, `nice_to_have`                                                                  |
| `company_size`       | `1-10`, `11-50`, `51-200`, `201-500`, `501-1000`, `1001-5000`, `5001+`                                    |
| `company_type`       | `startup`, `scaleup`, `enterprise`, `agency`, `non_profit`, `government`, `educational`                  |

NULL is the only "unknown / missing" value — no enum carries an
`unspecified` sentinel. Map unknown source strings to *no entry* (or
explicitly to `None`) rather than inventing one.

### Normalization-specific worked examples

#### JSON path — Lever

```yaml
normalization:
  fields:
    title:             [{strategy: jsonpath, path: raw.title}]
    company_name:      [{strategy: jsonpath, path: raw.company}]
    description_html:  [{strategy: jsonpath, path: raw.description_html}]
    apply_url:         [{strategy: jsonpath, path: raw.apply_url}]
    posted_at:         [{strategy: jsonpath, path: raw.posted_at}]
    primary_location:  [{strategy: jsonpath, path: raw.location}]
    employment_type:
      - strategy: enum_mapping
        path: raw.commitment
        mapping:
          Full-time: full_time
          Part-time: part_time
          Contract:  contract
          Intern:    internship
```

#### Ashby `compensation` salary

```yaml
normalization:
  fields:
    salary_ashby:    [{strategy: jsonpath, path: raw.compensation}]
    employment_type:
      - strategy: enum_mapping
        path: raw.employment_type
        mapping:
          FullTime:  full_time
          PartTime:  part_time
          Contract:  contract
          Intern:    internship
          Temporary: temporary
```

The `salary_ashby` target name is the trigger — the pipeline pulls
`salary_min` / `salary_max` / `salary_currency` / `salary_period` and a
verbatim `salary_tiers_raw` JSON list out of the Ashby compensation
block automatically.

#### Regex on free text — Actiris Brussels

```yaml
normalization:
  fields:
    title:             [{strategy: jsonpath, path: raw.title}]
    description_html:  [{strategy: jsonpath, path: raw.body_html}]
    description_plain: [{strategy: jsonpath, path: raw.body_text}]
    primary_location:  [{strategy: regex,
                          path: raw.body_text,
                          pattern: "Lieu\\s*:\\s*([^\\n]+)"}]
    contract_term:
      - strategy: regex
        path: raw.body_text
        pattern: "Type de contrat\\s*:\\s*([^\\n]+)"
        mapping:
          Durée indéterminée: permanent
          Durée déterminée:   fixed_term
          Apprentissage:      apprenticeship
          Saisonnier:         seasonal
    employment_type:
      - strategy: regex
        path: raw.body_text
        pattern: "Temps de travail\\s*:\\s*([^\\n]+)"
        mapping:
          Temps plein:   full_time
          Temps partiel: part_time
    salary_min_raw:    [{strategy: regex,
                          path: raw.body_text,
                          pattern: "€\\s*([\\d.,]+)\\s*/\\s*u"}]
    posted_at:         [{strategy: regex,
                          path: raw.info_block,
                          pattern: "Créé le (\\d{1,2} \\w+ \\d{4})"}]
    languages_html:    [{strategy: jsonpath, path: raw.body_html}]
```

The regex extractor produces a string; for fields that need canonical
enum values (`employment_type`, `contract_term`) the strategy carries an
inline `mapping:`, which the pipeline applies as post-extraction
canonicalization on the captured substring.

#### Fallback chain

```yaml
fields:
  apply_url:
    - {strategy: jsonpath,  path: raw.apply_url}
    - {strategy: heuristic, path: raw.description_html, value: first_url}
```

If `raw.apply_url` is missing/null, the heuristic extractor scans the
HTML description for the first `https?://…` URL and uses that. Both
strategies are recorded in `extraction_metadata.apply_url.strategy`.

## Skills

`skills_raw` keeps the skill text exactly as the portal shows it. When a portal
maps no `skills` list, `skills` is derived from that text by splitting it at
commas, semicolons and a final "and". When neither exists, the `enhancement`
block below can fill `skills` from the job description.

## `enhancement` block

The `enhancement:` block belongs to a portal, next to its `normalization:`
block. It configures the last step of the pipeline: after deduplication
(re)merges a cluster, one completion call fills every listed field that is still
NULL.

```yaml
portals:
  - id: <slug>
    enhancement:
      prompt_key: enhancement/default     # scaffold prompt (see below)
      timeout_seconds: 30.0               # optional per-call timeout override
      fields:                             # canonical cluster fields the call may fill
        - seniority
        - remote_policy
```

| Key | Required | Meaning |
|---|---|---|
| `prompt_key` | yes | A *scaffold* prompt under `packages/ai/.../prompts/library/enhancement/` (e.g. `enhancement/default`). It supplies the shared job content and the JSON output contract; the per-field instruction lines are drawn automatically from the matching `normalization/<field>` prompts. |
| `timeout_seconds` | no | Per-call timeout override. |
| `fields` | yes | A plain list of canonical cluster field names. Each must be a coercible enhancement field (validated against `ENHANCEMENT_FIELD_COERCERS`, excluding `job_versions`-only intermediates such as `skills_raw`) and have a `normalization/<field>` prompt. At least one is required. |

The model returns a single JSON object whose key for each field equals the
field name; each value is read via `jsonpath raw.<field>` and run through the
same canonical coercer the deterministic pipeline uses. Uncoercible values stay
NULL (and are recorded in the cluster's `enhancement_metadata`).

**Precedence.** Enhancement only fills fields left NULL after the merge, so a
value produced by normalization or by the recency-fill merge is never
overwritten. Whenever deduplication re-merges a cluster (a new member arrived),
enhancement is re-queued; the call is skipped entirely when no listed field is
empty, so re-runs are cheap.

The block is validated by
`opencareerbazaar_enhancement.EnhancementConfig` (Pydantic v2, `extra: forbid`)
and loaded via `opencareerbazaar_enhancement.load_enhancement_config`. A portal
without the block disables enhancement for its jobs (they are marked `skipped`).

## Ingestion worked examples

### JSON-API portal (Lever)

```yaml
- id: lever-palantir
  name: Lever board (Palantir)
  enabled: true
  base_url: https://api.lever.co
  default_driver: json_api
  request:
    user_agent: "opencareerbazaar-ingestion/0.1 (+https://opencareerbazaar.org)"
  rate_limit: { requests_per_minute: 30, concurrency: 1 }
  discovery:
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
  start_urls: ["/"]
  listing_links:
    selector: "a[href^='/jobs/']"
    external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
  pagination:
    strategy: page_param
    url_template: "/page/{page}"
    start_page: 2
    max_pages: 20   # incremental cap; a full run ignores this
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
    max_pages: 5   # incremental cap; a full run ignores this
  max_listings: 60   # incremental cap; a full run ignores this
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
  start_urls: ["/sitemapoffers-fr.xml"]
  listing_links:
    selector: "url > loc"
    href_source: text
    parser: xml
    external_id_pattern: "reference=(?P<id>\\d+)"
  max_listings: 25   # incremental cap; a full run ignores this
```

### RSS feed (single fetch, content lives in the feed)

```yaml
discovery:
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
representation of `raw` — used by the rescraper to detect real content
changes and by the normalizer to make `(job_id, content_hash)` writes
idempotent.

The normalization pipeline consumes this envelope verbatim and emits a
`NormalizedJobVersion` (see
[`packages/normalization/src/opencareerbazaar_normalization/contracts.py`](../packages/normalization/src/opencareerbazaar_normalization/contracts.py)).

## See also

- [`packages/ingestion/README.md`](../packages/ingestion/README.md) — ingestion package internals and driver/spec tables.
- [`packages/normalization/README.md`](../packages/normalization/README.md) — normalization package boundary.
- [`scripts/run_ingestion_demo.py`](../scripts/run_ingestion_demo.py) — live CLI driver for the ingestion side of this config.
- [`scripts/run_normalization_demo.py`](../scripts/run_normalization_demo.py) — live CLI driver for the normalization side of this config.
