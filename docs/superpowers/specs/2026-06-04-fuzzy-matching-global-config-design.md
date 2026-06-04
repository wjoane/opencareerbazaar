# Global fuzzy-matching configuration — design

**Date:** 2026-06-04
**Status:** Approved (design); pending implementation plan
**Scope:** `packages/shared`, `packages/normalization`, `packages/deduplication`, `apps/api`

## Problem

Fuzzy string matching is configured in two unrelated ways:

- **Enum normalization** uses Levenshtein *distance* mode, configurable through a
  three-level YAML hierarchy (per-key → field-level → global) plus two env vars
  (`NORMALIZATION_FUZZY_MAX_L_DIST`, `NORMALIZATION_FUZZY_MIN_LENGTH`).
- **Title deduplication** (tier 4) uses *similarity* mode with the threshold
  hardcoded to `DEFAULT_SIMILARITY_THRESHOLD = 90`, with no env or settings knob.

The per-portal/per-field YAML fuzzy controls (`EnumFieldFuzzy`, `EnumKeyFuzzy`)
are **unused** — no `fuzzy:` block exists in `config/portals.yml` or
`config/portals.example.yml`. They are dead configuration surface.

## Goal

Collapse all fuzzy-matching configuration to **three global env vars**, with **no
per-portal or per-field configuration**, while **keeping both matching modes**
(similarity for titles, distance for enums — they operate on different string-length
regimes and are not interchangeable).

## Non-goals

- Unifying the two modes into one. A single similarity threshold cannot reproduce
  distance-mode behavior for short enum keys; both modes stay.
- Per-field, per-key, or per-portal tuning. Explicitly removed.
- Changing the tiered-matcher ordering or any non-fuzzy tier.

## Configuration surface

| Env var | Type | Default | Applies to |
|---|---|---|---|
| `FUZZY_TITLE_THRESHOLD` | int 0–100 | `90` | tier-4 title dedup (similarity mode) |
| `FUZZY_ENUM_MAX_DIST` | int ≥ 0 | `1` | enum matching (Levenshtein distance mode) |
| `FUZZY_MIN_LENGTH` | int ≥ 0 | `5` | **both** consumers |

**Removed env vars:** `NORMALIZATION_FUZZY_MAX_L_DIST` → `FUZZY_ENUM_MAX_DIST`;
`NORMALIZATION_FUZZY_MIN_LENGTH` → `FUZZY_MIN_LENGTH`. Defaults are preserved, so
runtime behavior is unchanged for anyone not setting the old names. `Settings`
uses `extra="ignore"`, so a stale `NORMALIZATION_FUZZY_*` left in a `.env` is
silently ignored rather than erroring.

`Settings` has no `env_prefix`, so the new fields map directly:
`fuzzy_title_threshold` → `FUZZY_TITLE_THRESHOLD`,
`fuzzy_enum_max_dist` → `FUZZY_ENUM_MAX_DIST`,
`fuzzy_min_length` → `FUZZY_MIN_LENGTH` (matching is case-insensitive).

### `min_length` semantics (unified across both consumers)

Below the gate, **no fuzzy decision is made**:

- **Enum:** exact (normalized-equality) match only — already the current behavior.
- **Title:** tier 4 yields **no candidates at all** — not even for identical short
  titles. They can still cluster via the URL / strict / loose fingerprint tiers, but
  never via fuzzy title. (Chosen over an exact-equality short-circuit for simplicity.)

## Architecture

Approach: **construct configs at the composition root from `Settings`.**
`jobfitengine_shared.fuzzy` stays env-free (preserving the "shared is import-light /
env-free" boundary). The API `Settings` owns the three knobs; the Celery tasks read
them and inject value objects. This mirrors how `normalization_tasks.py` already
builds `EnumFuzzyDefaults` today.

```
Settings (apps/api/app/core/config.py)
  fuzzy_title_threshold, fuzzy_enum_max_dist, fuzzy_min_length
        │
        ├── normalization_tasks.py ── EnumFuzzyDefaults(max_l_dist, min_length)
        │                                   └── NormalizationPipeline ── EnumFuzzyMatcher
        │
        └── dedup_tasks.py ── TieredMatcher.default(title_threshold, min_length)
                                    └── FuzzyTitleTier(threshold, min_length)
```

## Component changes

### 1. `packages/shared/src/jobfitengine_shared/fuzzy.py`

- **Keep:** `FuzzyConfig` (dual-mode), `FuzzyStringMatcher`, `similarity_score`,
  `bounded_distance`, and the module constants `DEFAULT_SIMILARITY_THRESHOLD = 90`,
  `DEFAULT_MAX_EDIT_DISTANCE = 1`, `DEFAULT_MIN_LENGTH = 5` (canonical source for the
  env defaults).
- **Keep:** `DEFAULT_FUZZY_CONFIG` (the default arg of `FuzzyStringMatcher`, used only
  for normalization).
- **Delete:** the static presets `TITLE_FUZZY_CONFIG` and `ENUM_FUZZY_CONFIG` — once
  per-consumer configs are built from settings, these would be a second source of truth.

### 2. `packages/normalization/.../extractors/enum_fuzzy.py`

- `EnumFuzzyDefaults(max_l_dist, min_length)` is unchanged — still the injected value
  object, still constructed in `normalization_tasks.py` from settings.
- `_resolve_rules`: drop all `field.fuzzy` / `rule.fuzzy` reading; every rule uses the
  global `defaults.max_l_dist`. `_ResolvedRule` loses its per-rule `max_l_dist` and
  `fuzzy_enabled` fields.
- `_resolve_min_length`: deleted; use `defaults.min_length` directly.
- `_MATCHER` continues to use `DEFAULT_FUZZY_CONFIG` purely for `.normalize()`
  (normalization ignores threshold / max_dist).

### 3. `packages/normalization/.../config.py`

- **Delete** `EnumFieldFuzzy` and `EnumKeyFuzzy`.
- `EnumKeyRule` becomes `{canonical}` only (drop its `fuzzy` field).
- `EnumFieldMapping` loses its `fuzzy` field; the `_accept_legacy_flat` validator drops
  its `"fuzzy" not in v` clause (any dict without a `mappings` key is legacy-flat).
- With `extra="forbid"`, a stray `fuzzy:` key now raises a clear validation error.
  Safe — no real config uses one.

### 4. `apps/api/app/services/deduplication/matchers.py`

- `FuzzyTitleTier.__init__(self, *, threshold, min_length)`.
- `find_candidates`: normalize the version title once via `normalize_title`; if it is
  shorter than `min_length`, return `[]` (skip the tier). Per candidate: normalize its
  title once, skip if shorter than `min_length`, otherwise score the two
  already-normalized strings with `jobfitengine_shared.fuzzy.similarity_score`
  (assumes normalized input — avoids the double-normalization that calling
  `title_fuzzy_ratio` on raw titles would incur) and keep when `score >= threshold`.
- `TieredMatcher.default(*, title_threshold, min_length)` threads both into
  `FuzzyTitleTier`.

### 5. `apps/api/app/workers/dedup_tasks.py`

- At the `DeduplicationService(s)` construction site (line ~71), read
  `settings.fuzzy_title_threshold` and `settings.fuzzy_min_length`, build
  `TieredMatcher.default(title_threshold=..., min_length=...)`, and inject it via
  `DeduplicationService(s, matcher=...)`. Keeps the dedup package env-free.

### 6. `apps/api/app/core/config.py`

- Replace `normalization_fuzzy_max_l_dist` / `normalization_fuzzy_min_length` with:
  - `fuzzy_title_threshold: int = Field(default=90, ge=0, le=100)`
  - `fuzzy_enum_max_dist: int = Field(default=1, ge=0)`
  - `fuzzy_min_length: int = Field(default=5, ge=0)`

### 7. Docs & config

- `.env-example`: replace the two `NORMALIZATION_FUZZY_*` lines with the three
  `FUZZY_*` lines and an explanatory comment.
- `config/portals-yml-reference.md` and the normalization README: remove the `fuzzy:`
  block documentation; state that fuzziness is global-only via env.

## Trade-offs / accepted consequences

- **No per-field/per-key disable.** The only off-switch for enum fuzz is
  `FUZZY_ENUM_MAX_DIST=0` (exact-only everywhere). Accepted as a direct consequence of
  the global-only requirement.
- **Breaking config contract.** `fuzzy:` blocks and per-key `enabled` are no longer
  accepted by the schema. Impact is documentation-only because no real config uses them.
- **Env-var rename.** Old `NORMALIZATION_FUZZY_*` names stop being read. Defaults are
  preserved, so the only action needed is renaming any explicitly-set vars.

## Testing

- Rewrite `enum_fuzzy` / `config` tests that assert per-field/per-key override behavior.
- Add a regression test: a `fuzzy:` key in a normalization block is now rejected with a
  clear `ConfigValidationError`.
- Add `FuzzyTitleTier` tests: title shorter than `min_length` → no tier-4 candidates;
  threshold honored.
- Add a `Settings` test: the three `FUZZY_*` env vars parse with correct defaults and
  bounds.
- Update pipeline smoke tests that reference the old fuzzy config.

## Notes on working-tree state

`config.py`, `enum_mapping.py`, `test_config.py`, `test_pipeline_*.py`,
`portals.example.yml`, and `portals-yml-reference.md` already carry uncommitted
modifications at design time. This change builds **on top of** that working-tree state.
