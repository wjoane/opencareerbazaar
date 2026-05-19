# jobfitengine-deduplication

Status: Partially implemented.

Pure deduplication primitives: Pydantic contracts, enums, the
swappable `MergeStrategy` protocol with the default
`RecencyFillStrategy`, and a fuzzy-title helper used by the tier-4
matcher.

The package is implemented and tested. Runtime wiring is partial: SQLAlchemy
models, matcher tiers, and `DeduplicationService` live in `apps/api`, but
the Celery task and automatic outbox creation are not wired yet.

## Local quickstart

```bash
cd packages/deduplication
python -m pytest
```

## Boundary

This package is **SQLAlchemy-free**. The SQLAlchemy-bound matchers,
`TieredMatcher` orchestrator, and `DeduplicationService` live in
`apps/api/app/services/deduplication/`.

See `docs/components/deduplication/README.md` for the component-wide
overview.
