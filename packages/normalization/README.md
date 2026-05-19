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

## Boundary

This package does not touch SQLAlchemy. Persistence lives in `apps/api/app/services/normalization`.
