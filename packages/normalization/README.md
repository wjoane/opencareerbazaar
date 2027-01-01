# opencareerbazaar-normalization

Status: Implemented.

Deterministic extraction, normalization, and validation of raw scraped job listings.

Consumes ``RawScrapeResult`` envelopes from ``opencareerbazaar-ingestion`` and produces validated ``NormalizedJobVersion`` Pydantic documents.

Canonical job-domain enums (``EmploymentType``, ``Seniority``, ``RemotePolicy``, …) live in ``opencareerbazaar_shared.enums``. This package's ``enums`` module holds only the pipeline-state enums: ``NormalizationStatus``, ``ExtractionStrategy``, ``ValidationStatus``.

## Local quickstart

```bash
pip install -e ".[dev]"
pytest
```

## Public API

The package `__init__` exports the primary entry points:

```python
from opencareerbazaar_normalization import (
    NormalizationPipeline,
    load_normalization_configs,
    NormalizedJobVersion,
)
```

Sub-package façades export only the symbols consumed by production code:

- `opencareerbazaar_normalization.normalizers` — `normalize_date`,
  `parse_actiris_languages_html`, `normalize_locations`, `NormalizedSalary`,
  `normalize_salary_from_ashby_compensation`, `normalize_salary_from_regex`.
- `opencareerbazaar_normalization.validators` — `is_iso_currency`, `is_valid_url`.

Symbols only used in tests (`is_iso_country`, `is_iso_language`,
`is_valid_email`, `salary_in_range`, `normalize_boolean`) were intentionally
removed from the `__init__` façades after the M8 dead-code sweep. Tests
import them directly from their concrete submodule
(`validators.format_check`, `validators.range_check`, `normalizers.boolean`).

`NormalizationPipeline.run(envelope, config, company_name=None)`: a given
`company_name` replaces the extracted one. The worker passes the registered
company for jobs of a company's own ATS board.

`normalize_locations` returns one row per place. Semicolons separate places, and
text without a recognizable place gives one row with only the text.

## LLM extractor and canonical-field coercion

The `llm` strategy (`extractors/llm.py`) renders a **versioned prompt** from
`opencareerbazaar_ai` (selected by `prompt_key`), resolves its `input_vars` from
earlier-extracted fields, and calls the completion gateway
(`opencareerbazaar_llm_gateway`). The gateway is injected into `NormalizationPipeline`
as an optional dependency; when it is not configured the strategy returns
`found=False` and the pipeline falls through to the next strategy. The extractor
never logs prompt or response text. See `config/portals-yml-reference.md` for the
config surface and a worked work-from-anywhere example.

Every modeled `job_versions` canonical field is producible through the pipeline:
`normalizers/coerce.py` holds a declarative `{field: coercer}` registry
(`CANONICAL_FIELD_COERCERS`) that maps an extracted raw value to its typed
canonical value (enum / int / Decimal / bool / list / clean string) or `None`.
Any extractor (`jsonpath`, `regex`, `llm`, …) can therefore fill any canonical
field; a value that cannot be coerced becomes `None` and is flagged `INVALID` in
`extraction_metadata`.

## Enhancement stage (moved in M21)

The single-call LLM gap-fill lives in `packages/enhancement`
(`opencareerbazaar_enhancement`) since M21 and runs *after deduplication* on
merged job clusters. This package still owns the deterministic machinery it
reuses — the `jsonpath` extractor, `ENHANCEMENT_FIELD_COERCERS`, and the
`ExtractionError` contract are exported for it. The per-field `llm` strategy
above is unaffected: it runs *inside* normalization. See
`packages/enhancement/README.md`.

## Boundary

This package does not touch SQLAlchemy. Persistence lives in `apps/api/app/services/normalization`.

## Deferred extractor ideas

These approaches were considered but not implemented in the MVP. Each is a viable next step depending on which fields are hardest to cover with the current regex + LLM pipeline.

### Specialized parsers for structured sub-fields

- **Dates / relative time**: [`dateparser`](https://dateparser.readthedocs.io/) handles natural-language expressions ("3 years ago", "since January 2023") that regex struggles with.
- **Salary / money**: [`price-parser`](https://github.com/scrapinghub/price-parser) or [`babel`](https://babel.pocoo.org/) parse currency symbols, ranges, and period suffixes (e.g. "€60k–€80k/yr") more robustly than hand-rolled patterns.
- **Phone / email**: [`phonenumbers`](https://github.com/daviddrysdale/python-phonenumbers) for structured phone parsing; standard `email-validator` for addresses.

These are drop-in normalizers that sit after a text extraction step and require no training data.

#### Dateparser assessment

`dateparser` is a good deferred replacement for the current date normalizer when broader locale or relative-date support is needed. The current implementation in `normalizers/date.py` keeps explicit `datetime` and epoch-millisecond handling, manually translates a small French month table, strips a few French prefixes, and then falls back to `python-dateutil` fuzzy parsing. A future implementation should keep the deterministic fast paths for `datetime` and epoch milliseconds, then use `dateparser.parse()` with explicit languages/locales instead of open language detection. For `locale_hint="fr"`, pass French directly instead of translating month names to English.

Use explicit settings for UTC behavior, such as `TIMEZONE`, `TO_TIMEZONE`, and `RETURN_AS_TIMEZONE_AWARE`, so parsed values continue to normalize to UTC. If the pipeline needs to reject incomplete dates or track date granularity, prefer `DateDataParser` because it exposes the parsed period. Avoid using `search_dates` as a general long-text scanner until portal-specific tests cover it; the upstream documentation describes that feature as limited. The benefit is lower custom parsing code and better locale/relative-date coverage, not guaranteed runtime speed. When adopting it, update `pyproject.toml`, this README, and the date normalizer tests in the same change.

### Gazetteer / dictionary lookup

Pre-built lists of known values (job titles, skills, locations, industries) matched with `spaCy`'s `PhraseMatcher` or the [Aho-Corasick](https://pypi.org/project/pyahocorasick/) algorithm.

- Fast and deterministic; no model serving required.
- Covers the bulk of structured enum fields (skills, industry, location) without LLM cost.
- Requires maintaining vocabulary lists; works best when the controlled vocabulary is stable.

### Trained sequence-labeling models (NER)

`spaCy` with a fine-tuned NER model (transformer-backed or BiLSTM-CRF) for fields where surrounding context matters — e.g. distinguishing a company name from a product name, or a required skill from a preferred one.

- Higher accuracy than gazetteers on ambiguous text.
- Requires labeled training data and a model artifact in the deployment environment.
- CRF models (`sklearn-crfsuite`) are lightweight and interpretable if transformer overhead is not acceptable.

### Combinatorial / grammar-based parsers

[`pyparsing`](https://pyparsing-docs.readthedocs.io/), [`Lark`](https://lark-parser.readthedocs.io/), or [`parsimonious`](https://github.com/erikrose/parsimonious) for sub-text with predictable internal structure (e.g. salary ranges, benefit bullet lists, seniority ladders).

- More expressive and composable than regex; grammars are easier to unit-test.
- Best applied to a narrow text window selected by a prior keyword-match step rather than to the full job description.

### Hybrid: keyword windowing + narrow parser

Locate a section anchor keyword ("salary", "required experience", "location") then apply a specialized parser or dictionary match to the surrounding text window. Combines the speed of keyword search with the precision of a dedicated parser without full-document NER inference.
