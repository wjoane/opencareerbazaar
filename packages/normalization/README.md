# jobfitengine-normalization

Status: Implemented.

Deterministic extraction, normalization, and validation of raw scraped job listings.

Consumes ``RawScrapeResult`` envelopes from ``jobfitengine-ingestion`` and produces validated ``NormalizedJobVersion`` Pydantic documents.

See the design spec at `docs/superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md`.

## Local quickstart

```bash
pip install -e ".[dev]"
pytest
```

## Public API

The package `__init__` exports the primary entry points:

```python
from jobfitengine_normalization import NormalizationPipeline, load_normalization_configs, NormalizedJobVersion
```

Sub-package façades export only the symbols consumed by production code:

- `jobfitengine_normalization.normalizers` — `normalize_date`,
  `parse_actiris_languages_html`, `normalize_locations`, `NormalizedSalary`,
  `normalize_salary_from_ashby_compensation`, `normalize_salary_from_regex`.
- `jobfitengine_normalization.validators` — `is_iso_currency`, `is_valid_url`.

Symbols only used in tests (`is_iso_country`, `is_iso_language`,
`is_valid_email`, `salary_in_range`, `normalize_boolean`) were intentionally
removed from the `__init__` façades after the M8 dead-code sweep. Tests
import them directly from their concrete submodule
(`validators.format_check`, `validators.range_check`, `normalizers.boolean`).

## Boundary

This package does not touch SQLAlchemy. Persistence lives in `apps/api/app/services/normalization`.

## Deferred extractor ideas

These approaches were considered but not implemented in the MVP. Each is a viable next step depending on which fields are hardest to cover with the current regex + LLM pipeline.

### Specialized parsers for structured sub-fields

- **Dates / relative time**: [`dateparser`](https://dateparser.readthedocs.io/) handles natural-language expressions ("3 years ago", "since January 2023") that regex struggles with.
- **Salary / money**: [`price-parser`](https://github.com/scrapinghub/price-parser) or [`babel`](https://babel.pocoo.org/) parse currency symbols, ranges, and period suffixes (e.g. "€60k–€80k/yr") more robustly than hand-rolled patterns.
- **Phone / email**: [`phonenumbers`](https://github.com/daviddrysdale/python-phonenumbers) for structured phone parsing; standard `email-validator` for addresses.

These are drop-in normalizers that sit after a text extraction step and require no training data.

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
