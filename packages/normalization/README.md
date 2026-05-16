# Normalization package

> **Status: design + plan complete, implementation not yet started.**
> See the component README for the full concept and milestone plan:
> [`docs/components/normalization/README.md`](../../docs/components/normalization/README.md).

Reusable deterministic extraction, transformation, normalization, and validation of raw scraped job listings into canonical Pydantic contracts.

This package will not know about FastAPI routes, Celery task decorators, SQLAlchemy sessions, or deployment settings. The API application owns those integrations and injects sessions, configs, and storage clients into the persistence layer that wraps this package — mirroring the boundary already established by [`jobfitengine-ingestion`](../ingestion/README.md).

## Responsibilities

- Load and validate per-portal `normalization:` blocks from `portals.yml` via Pydantic contracts.
- Extract source fields from raw envelopes using ordered fallback strategies (JSON path → HTML → regex → enum mapping → heuristic).
- Sanitize HTML and convert to markdown for description fields.
- Normalize dates, salary, booleans, locations, and language requirements into canonical types.
- Validate per-field values (format, range, ISO codes) before they reach persistence.
- Compute a stable `fingerprint_hash` over canonical identity fields for downstream cross-portal dedup.
- Emit a `NormalizedJobVersion` Pydantic document carrying full per-field provenance (`extraction_metadata`) and per-field failure records (`extraction_errors`).

## Non-responsibilities

- SQLAlchemy ORM, Alembic migrations, or any database access.
- FastAPI route handlers.
- Celery scheduling and task registration.
- Cross-portal deduplication of jobs.
- LLM calls beyond a stub fallback (the LLM extractor returns `found=False` with a clear "not implemented" error; the pipeline falls through to the next strategy).
- Object storage I/O. Raw envelopes are passed in as dicts; the caller loads them.

## Design principles

- Stay independent of FastAPI route handlers and worker task decorators.
- Expose small, composable interfaces with Pydantic input and output contracts.
- Write unit tests before connecting package code to background workers.
- Do not call external systems directly from utility functions; inject clients instead. LLM calls in particular go through the (future) `packages/ai/llm_gateway`, never directly.
- Keep extractors and normalizers deterministic; isolate stochastic behavior (LLM) behind a single explicit strategy.
- Treat raw scraped data as source-specific evidence, not as the canonical job schema. The canonical schema lives in `apps/api/app/models/canonical.py`; this package's output is the bridge.
- Provenance is mandatory: every successful extraction records its strategy + source path in `extraction_metadata`; every failure records its attempted strategies in `extraction_errors`.

## Internal layout (target)

```text
src/jobfitengine_normalization/
  __init__.py            # public surface
  enums.py               # StrEnum mirror of every Postgres ENUM (single source of truth)
  contracts.py           # NormalizedJobVersion + NormalizedCompany / Location / Language
  config.py              # FieldMappingConfig + load_normalization_configs
  fingerprint.py         # sha256-of-canonical-fields helper
  extractors/
    base.py              # ExtractorStrategy Protocol + ExtractionResult
    jsonpath.py          # delegates to jobfitengine_ingestion.mapping.extract
    regex.py
    html_to_markdown.py  # markdownify + bleach sanitization
    css_selector.py      # BeautifulSoup, supports text / attr / html / texts modes
    enum_mapping.py      # rapidfuzz fuzzy fallback, threshold configurable per field
    literal.py
    heuristic.py         # first_email, first_url
    llm.py               # stub — raises "not implemented" so config validates
  transformers/
    string_cleanup.py    # trim, collapse whitespace, normalize line breaks, strip invisibles
    url_normalize.py     # delegates to jobfitengine_ingestion.urls.canonicalize_url
  normalizers/
    date.py              # dateutil + epoch-ms + French locale month names
    salary.py            # Ashby tiers + regex extraction
    boolean.py
    location.py          # pycountry + US-state heuristic + multi-country splitting
    language.py          # Actiris CEFR breakdown parser
  validators/
    format_check.py      # is_iso_country, is_iso_currency, is_iso_language, is_valid_url, is_valid_email
    range_check.py
  pipeline.py            # NormalizationPipeline (extract → transform → normalize → validate → assemble)
tests/
  conftest.py
  fixtures/              # one trimmed real raw envelope per portal
  test_enums.py
  test_contracts.py
  test_config.py
  test_fingerprint.py
  test_extractor_jsonpath.py
  test_extractor_regex.py
  test_extractor_html_to_markdown.py
  test_extractor_css_selector.py
  test_extractor_enum_mapping.py
  test_extractor_literal.py
  test_extractor_heuristic.py
  test_extractor_llm_stub.py
  test_transformer_string_cleanup.py
  test_transformer_url_normalize.py
  test_normalizer_date.py
  test_normalizer_salary.py
  test_normalizer_boolean.py
  test_normalizer_location.py
  test_normalizer_language.py
  test_validators.py
  test_pipeline_smoke.py
  test_pipeline_per_portal.py   # parametrized over the 7 demo portals
```

## Strategy registry

| Strategy           | Use case                                                                | Reaches for first when… |
|--------------------|-------------------------------------------------------------------------|--------------------------|
| `jsonpath`         | Structured JSON envelopes (`json_api`, `rss_feed`, ld+json)             | Source field has a stable dotted path |
| `html_to_markdown` | Sanitized HTML → markdown                                               | Description bodies; always sanitize before storing |
| `regex`            | Embedded values in free text                                            | Salary hidden in body text, locale dates, IDs |
| `css_selector`     | Specific DOM fragments in HTML blobs                                    | Tables, sibling-of-label patterns the ingestion `html` driver didn't pre-extract |
| `enum_mapping`     | Map portal-specific strings to canonical enums; fuzzy fallback enabled  | `employment_type`, `remote_policy`, `contract_term` |
| `literal`          | Always returns the configured value                                     | "This portal is always full-time remote" |
| `heuristic`        | Deterministic rules like first email / first URL                        | Last-mile fallbacks |
| `llm`              | Free-text → structured (stub today)                                     | When the LLM gateway lands; today returns `found=False` with a clear error |

Strategies in a field's `fields[name]` list are tried in order until one returns `found=True`. A failed strategy is recorded in `extraction_metadata[field].strategies_attempted` for debugging.

## Pydantic output contract

The package's public output is `NormalizedJobVersion`. The persistence layer in `apps/api/app/services/normalization/` converts it to ORM rows. Highlights:

- Single source of truth for valid enum values: every `enums.py` `StrEnum` is also the Python class given to `sqlalchemy.Enum(...)` in the canonical models.
- Children carried inline: `company: NormalizedCompany`, `locations: list[NormalizedLocation]`, `languages: list[NormalizedLanguage]`.
- Frozen models (`model_config = ConfigDict(frozen=True)`) so an emitted version cannot be silently mutated downstream.
- Model validators enforce: `salary_min <= salary_max`, `experience_min_years <= experience_max_years`, `partial=True ⇒ extraction_errors is non-empty`.
- `extraction_metadata` is a free-form `dict[str, Any]` keyed by output column. The expected per-field shape is documented in the spec §9 and enforced by the pipeline, not by a Pydantic model — keeping the JSONB doc evolvable without a migration.

## Test strategy

Package tests will use:
- Hand-trimmed real raw envelopes from `data/raw/ingestion/` as fixtures (kept small; only the description body is truncated).
- A bundled `FakeHttpClient` for any test that ends up exercising the LLM stub.
- No Postgres dependency — `NormalizedJobVersion` is exercised against itself.
- No real career portal contact.
- No real LLM provider contact (the LLM extractor is a stub).

Per-portal pipeline tests are parametrized over the seven configured portals so adding a new portal config means writing one fixture + one parameter, not a whole test file.

The CLI demo at [`scripts/run_normalization_demo.py`](../../scripts/run_normalization_demo.py) (planned, M22) is the manual end-to-end check against the on-disk raw envelopes.

## Related

- [Ingestion package](../ingestion/) — produces the raw envelopes this package consumes.
- [Component README](../../docs/components/normalization/README.md) — full concept, schema, idempotency rules, milestone plan.
- [Design spec](../../docs/superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md).
- [Implementation plan](../../docs/superpowers/plans/2026-05-16-extraction-normalization-mvp.md).
