# jobfitengine-enhancement

Status: Implemented (M21).

Post-deduplication LLM enhancement: one completion call per merged job
cluster that gap-fills canonical fields the deterministic pipeline and the
merge left NULL.

## Position in the pipeline

```
ingestion (discovery -> scraping) -> normalization -> deduplication -> enhancement
```

Enhancement is the terminal stage. It runs on `job_clusters` rows (merged,
cross-portal), not on per-portal `job_versions` — this is the M21 reorder of
the original M15 design, which enhanced each version before deduplication.
Enhancing once per cluster avoids spending LLM calls on rows that
deduplication merges away, and the enhanced values belong to the canonical
cluster record. Whenever deduplication re-merges a cluster snapshot (a new
member arrived), it re-enqueues enhancement; the pipeline short-circuits
without an LLM call when no whitelisted field is empty.

## Public surface

- `EnhancementConfig` — global config model: `prompt_key`, `fields`
  whitelist, optional `timeout_seconds`. Every field must be coercible
  (`ENHANCEMENT_FIELD_COERCERS`) and have a `normalization/<field>` prompt.
- `load_enhancement_config(path)` — reads the **document-level**
  `enhancement:` block from `portals.yml` (mtime-cached). Returns `None`
  when the block is absent (enhancement disabled, clusters marked SKIPPED).
  Per-portal `enhancement:` blocks are deprecated since M21 and ignored.
- `EnhancementPipeline` / `EnhancementResult` — the single-call pipeline:
  compose prompt from the cluster's `title`/`description_plain`, parse the
  JSON response, coerce each value, return updates + per-field metadata +
  errors. Permanent LLM failures are swallowed (gaps stay NULL); transient
  gateway failures re-raise for Celery autoretry.

## Boundaries

SQLAlchemy-free. The cluster-keyed `enhancer_jobs` outbox, the
`enhance_cluster` Celery task, and all DB access live in
`apps/api/app/workers/enhancement_tasks.py`.

Depends on `jobfitengine_normalization` (jsonpath extractor, field
coercers, `ExtractionError`, blank/shorten helpers), `jobfitengine_ai`
(versioned prompts), `jobfitengine_llm_gateway` (completion client), and
`jobfitengine_shared` (logging). The dependency on normalization is one-way
by design: enhancement is strictly downstream.

## Developer workflow

```bash
cd packages/enhancement
pytest tests
ruff check . && mypy src && pylint src/jobfitengine_enhancement tests
```

Or via Docker from the repo root: `make test-enhancement` / `make lint-enhancement`.

Logging component: `enhancement` (env: `LOG_ENHANCEMENT_LEVEL`); the domain
is `general` because clusters span portals.
