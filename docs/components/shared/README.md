# Shared component

Status: Implemented (M8).

Cross-package utilities consumed by deduplication, normalization, and
the API. See `packages/shared/README.md` for the API reference and
`docs/superpowers/specs/2026-05-31-shared-fuzzy-string-matching-design.md`
for the design.

## Responsibilities

- One string-identity normalizer (`text.normalize_for_match`): lower +
  strip + accent fold + whitespace collapse.
- One fuzzy matching surface (`fuzzy.FuzzyStringMatcher`) with a clear
  score (`similarity`) vs decision (`matches`) split and presets for
  title dedup and enum normalization.
- Shared multi-line whitespace cleaners for the HTML/text extractors.
- One structured file logger (`jobfitengine_shared.logging`): loguru-backed,
  plain-text, per-component/portal/date files, env-configured levels, `LogSink`
  target interface (file only today). See the ADR
  `docs/decisions/0002-structured-plain-text-logging.md`.

## Dependency position

`ingestion` depends on `shared` for logging only; `normalization` and
`deduplication` depend on `shared[fuzzy]` (logging + rapidfuzz). `rapidfuzz`
is an optional extra so that a plain `shared` install (used by `ingestion`)
does not pull it in.

```
shared (loguru only) ──────────────────────────┐
                                               ▼
shared[fuzzy] (+ rapidfuzz) ──→ normalization ──→ deduplication
                                               ▲
                                           ingestion
```

Install with extras for fuzzy-matching consumers:

```
pip install "jobfitengine-shared[fuzzy]"   # normalization, deduplication
pip install "jobfitengine-shared"          # ingestion (logging only, no rapidfuzz)
pip install "jobfitengine-shared[fuzzy,dev]"  # shared development / fuzzy tests
```
