# opencareerbazaar-shared

Cross-package utilities. Depend on this package instead of
reimplementing string normalization or fuzzy matching.

## Modules

### `opencareerbazaar_shared.text` (stdlib only)

- `normalize_for_match(value, *, case_sensitive=False, fold_accents=True,
  collapse_ws=True)` — the single string-identity normalizer. Use it
  for any "canonicalize a string before comparing or looking it up"
  need (lowercasing, accent folding, whitespace collapse). Idempotent.
- `collapse_whitespace(value)` — collapse all whitespace runs to one
  space and strip.
- `strip_accents(value)` — drop combining marks (NFKD).
- `collapse_inline_whitespace(text)` / `collapse_blank_lines(text)` —
  multi-line cleaners that preserve newlines; used by the HTML/text
  extractors.

- `repair_mojibake(text)` — repair UTF-8 text that was decoded as Windows-1252.

Importing this module does NOT pull in rapidfuzz.

### `opencareerbazaar_shared.urls` (stdlib only)

- `canonicalize_url(listing_url, *, source_page_url=None, base_url="")` —
  stable canonical form of a URL for deduplication (resolve relative, drop
  fragment, lowercase scheme/host, drop default port, strip tracking params,
  sort remaining params, trim trailing slash).
- `resolve_url(listing_url, *, source_page_url, base_url)` — resolve a
  possibly-relative URL against the page or base URL.

Moved here from `opencareerbazaar_ingestion` in M14.

### `opencareerbazaar_shared.mapping` (stdlib only)

- `extract(value, path)` — read a value at a restricted JSON path
  (`a.b[0].c`); returns `None` for missing paths rather than raising.
- `apply_field_map(source, field_map)` — apply a
  `{key: path | {"literal": v} | {"join": [...], "separator": s, "each": path}}`
  map against `source`, returning `(raw, paths, partial)`.
- `join_values(values, separator)` — join usable values, or `None` if none.
- `FieldSpec = str | dict[str, Any]`.

Moved here from `opencareerbazaar_ingestion` in M14.

### `opencareerbazaar_shared.enums` (stdlib only)

Canonical job-domain `StrEnum` vocabulary — `JobStatus`, `EmploymentType`,
`ContractTerm`, `Seniority`, `RemotePolicy`, `WfaPolicy`, `VisaSponsorship`,
`SalaryPeriod`, `EducationLevel`, `CefrLevel`, `LanguageRequirement`,
`CompanySize`, `CompanyType`. Single source of truth for the values mirrored
by the Postgres native ENUM types, the normalization/deduplication Pydantic
contracts, and the SQLAlchemy column definitions. `NULL` is the only
"unknown / missing" value — no enum carries an `unspecified` sentinel.

Also exports `CEFR_ORDER: tuple[CefrLevel, ...]` — the CEFR levels ordered
lowest to highest (`A1 … C2, NATIVE`). Single source of truth for ranking
`CefrLevel` values, shared by the cluster language filter and the
`packages/matching` fit-features so both rank proficiency identically.

Moved here from `opencareerbazaar_normalization` in M14. (The pipeline-state enums
`NormalizationStatus`, `ExtractionStrategy`, `ValidationStatus` stay in
`opencareerbazaar_normalization.enums`.)

### `opencareerbazaar_shared.fuzzy` (rapidfuzz)

- `FuzzyStringMatcher(config)` with:
  - `similarity(left, right) -> int` — a 0-100 score (no decision).
  - `matches(left, right) -> bool` — a decision (threshold/distance and
    `min_length` gate applied internally; empty never matches).
  - `distance(left, right, *, max_distance=None) -> int`.
  - `normalize(value) -> str`.
- Presets: `DEFAULT_FUZZY_CONFIG`, `TITLE_FUZZY_CONFIG` (similarity ≥ 90),
  `ENUM_FUZZY_CONFIG` (edit-distance ≤ 1, min length 5).
- Defaults: `DEFAULT_SIMILARITY_THRESHOLD=90`, `DEFAULT_MAX_EDIT_DISTANCE=1`,
  `DEFAULT_MIN_LENGTH=5`.

### `opencareerbazaar_shared.logging` (loguru)

Structured plain-text file logging. One line per event at
`<LOG_DIR>/<component>/<domain>/<YYYY-MM-DD>.log`.

```python
from opencareerbazaar_shared.logging import get_logger
log = get_logger("ingestion", "workew")   # domain = portal id, or "general"
log = get_logger("normalization")         # portal of the current portal_log_scope, else "general"
log.info("scan complete", jobs=42)
log.error("scrape failed", exc=err)        # one-line error="..."; traceback only at TRACE verbosity
```

- Levels: `trace/debug/info/warn/error/fatal`.
- Config (env): `LOG_LEVEL` global; `LOG_<COMPONENT>_LEVEL` per component
  (`LOG_INGESTION_LEVEL`, `LOG_NORMALIZATION_LEVEL`, `LOG_DEDUPLICATION_LEVEL`,
  `LOG_ENHANCEMENT_LEVEL`, `LOG_DOCUMENTS_LEVEL`, `LOG_MATCHING_LEVEL`,
  `LOG_API_LEVEL`); `LOG_DIR` root. Or
  `configure(level=..., component_levels=..., log_dir=...)`.
- Shared helpers that run for one portal but do not know which use
  `get_logger(component)` without a domain. The caller that knows the portal
  wraps the work in `with portal_log_scope(portal_id):`.
- Targets are pluggable via the `LogSink` interface; only `FileLogSink` ships today.
- Correlation id: set via the API middleware / Celery hook, rendered in its own bracket.
- Secrets are redacted by key name (including compound keys like ``s3_secret_access_key``); exception message text is additionally scanned for ``key=value`` and ``Bearer <token>`` patterns.

## When to use which

- Need a **score**? `similarity`.
- Need a **yes/no**? `matches` (or `bounded_distance` ≤ N for a custom
  engine like the enum matcher).
- Need a **canonical key** for a dict/DB lookup, no fuzziness?
  `text.normalize_for_match`.

Defaults fold accents and collapse whitespace. Override per call (text)
or per `FuzzyConfig` (fuzzy) when a component needs different behavior.
