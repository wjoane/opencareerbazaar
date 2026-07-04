# jobfitengine-deduplication

Status: Implemented (M3, extended M13/M21).

Pure deduplication primitives: Pydantic contracts, enums, the
swappable `MergeStrategy` protocol with the default
`RecencyFillStrategy`, and a fuzzy-title helper used by the tier-4
matcher.

Depends only on `jobfitengine-shared` (no longer on `jobfitengine-normalization`):
canonical job-domain enums come from `jobfitengine_shared.enums`, while this
package's own `enums` module holds the dedup-specific `MatchReason` and
`DedupJobStatus`.

The package is implemented and tested, and fully wired at runtime: the
`deduplicate_version` Celery task and automatic `dedup_jobs` outbox creation
shipped with the M3 MVP. Since M21 the service also queues the cluster-keyed
`enhancer_jobs` outbox after every snapshot (re)merge, handing off to the
terminal enhancement stage (`packages/enhancement`).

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
