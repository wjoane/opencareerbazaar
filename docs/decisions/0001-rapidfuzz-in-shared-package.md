# ADR 0001: rapidfuzz lives in the shared package

**Status:** Accepted (2026-05-31)

## Context

Fuzzy matching (rapidfuzz Levenshtein) was duplicated in the
deduplication and normalization packages, each declaring rapidfuzz
directly. We consolidated it into `jobfitengine-shared`.

## Decision

`jobfitengine-shared` declares `rapidfuzz` as a hard dependency, but
isolates it to the `fuzzy` module. The `text` module is stdlib-only, so
consumers that need only normalization can `import
jobfitengine_shared.text` without loading rapidfuzz.

Only packages that already used rapidfuzz (deduplication, normalization,
and transitively apps/api) take the new `jobfitengine-shared`
dependency. The upstream ingestion package is intentionally NOT given
the dependency yet (see the shared component doc follow-up).

## Consequences

- Single rapidfuzz version pin for the repo.
- One matching implementation and one normalizer to test and tune.
- A future stdlib-only consumer of `text` would still pull rapidfuzz
  transitively if it depends on the package as a whole; revisit with an
  optional extra if that case appears.
