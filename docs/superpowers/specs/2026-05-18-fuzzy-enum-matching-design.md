# Fuzzy Enum Matching — Design

**Date:** 2026-05-18
**Component:** `packages/normalization`
**Status:** Draft
**Author:** brainstormed via superpowers:brainstorming
**Upstream specs:**
- [`2026-05-16-extraction-normalization-mvp-design.md`](2026-05-16-extraction-normalization-mvp-design.md) — original MVP spec; introduced `EnumMappingExtractor` with a hard-coded `fuzzy_threshold=90` rapidfuzz ratio.
- [`2026-05-17-recursive-iterative-extraction-design.md`](2026-05-17-recursive-iterative-extraction-design.md) — M2.1; unrelated to enum matching, merged ahead of this work.

**Branch:** `feature/M2.2-improve-fuzzy-mapping`.

---

## 1. Context

The MVP normalization pipeline canonicalizes portal-specific strings (`"Full-time"`, `"TELECOMMUTE"`, …) into canonical enum values (`full_time`, `remote`, …) via per-portal `enum_mappings:` blocks in `config/portals.example.yml`. The MVP implementation has two limitations that surface as soon as portals add new sources or copy is inconsistent:

1. **Tuning is global, not per-rule.** `EnumMappingExtractor.__init__` hard-codes `fuzzy_threshold=90` (a rapidfuzz similarity ratio). Authors cannot loosen fuzziness for one field that ships noisy free text, nor tighten it for a field with short canonical keys where any drift is risky.
2. **Two matching paths drift.** `EnumMappingExtractor` (used when `strategy: enum_mapping`) does exact + fuzzy. `pipeline._apply_enum_mapping` (used when a different strategy like `regex` extracts a string that still needs canonicalization) does **exact only**. Same mapping table; different behavior depending on which strategy produced the string.
3. **Short-string false positives.** A ratio threshold of 90 lets `"FT"` and `"PT"` match each other (ratio 100 case-insensitive; or distance 2 if we flipped to distance). Today nothing prevents that.

This spec adds **per-rule fuzziness configuration** with `.env`-backed global defaults, **unifies** the two matching paths behind one engine, and **gates fuzz on a minimum input length** to suppress short-string false positives.

## 2. Objective

Let per-portal YAML configs express:

- A field-level fuzzy policy: max Levenshtein distance + minimum raw-input length.
- A per-source-key override that loosens, tightens, or disables fuzz for one entry.
- Inheritance from a global `.env`-driven default when a field declares no policy.

Both the `enum_mapping` extraction strategy **and** the post-extraction canonicalization step in `pipeline._apply_enum_mapping` consume the same matcher. Provenance (`extraction_metadata.<field>.source_path`) reflects the new distance-based semantics: `enum_mapping[fuzzy:dist=N]` and `enum_mapping[exact]`.

**Non-goals (see §11):** introducing a new fuzz library; substring fuzzy matching; embedding-based matching; learned vocabularies; per-portal global fuzz policy outside the per-field config.

## 3. Decisions

| # | Decision | Rationale |
|---|---|---|
| 1 | Stay on `rapidfuzz`; use `rapidfuzz.distance.Levenshtein.distance` (edit-distance), not `fuzz.ratio` (similarity ratio) | The user's `max_l_dist` parameter is edit-distance; rapidfuzz exposes it natively without adding a dependency. `fuzzysearch` was considered (its `find_near_matches` substring API) and rejected in brainstorming — full-string matching is what enum canonicalization needs. |
| 2 | Config granularity: **field-level default + per-key override** | One global default per `.env`, one field-level block per `enum_mappings.<field>`, optional per-key override on individual entries. Maximally flexible without forcing every author to write boilerplate. |
| 3 | `min_length` gates raw input only (not mapping key) | The mapping key is fixed at design time; if an author wants a short key to never fuzz-match, they set `fuzzy: {enabled: false}` on that key. The gate exists to suppress spurious fuzz on noisy short inputs. |
| 4 | Single `EnumFuzzyMatcher` shared by `EnumMappingExtractor` and `pipeline._apply_enum_mapping` | Same mapping table → same behavior, regardless of which strategy fed it. One engine to test. |
| 5 | Drop the flat-shorthand schema (`enum_mappings.<field>: {src: canonical}`) at field level; require `mappings:` key | The new field-level fuzz block sits as a sibling of `mappings:`; allowing both shapes at the same key produces ambiguous YAML. The per-key shorthand (`Key: canonical_string`) is preserved as a write convenience. |
| 6 | `.env` defaults flow into the package via `EnumFuzzyDefaults` passed to `NormalizationPipeline.__init__` | Preserves the package's env-free invariant established at MVP. The API layer (`apps/api/app/services/normalization/factories.py`) reads `Settings` and constructs the value object; tests construct it inline. |
| 7 | Resolve per-key override + field default + global default **at config-load time** (eager bake) | Each rule carries its final resolved `max_l_dist`/`min_length`/`enabled`. Match-time code reads pre-resolved values; no chain-walking on hot paths. |
| 8 | Tie-break on equal distance: first declared key wins (stable iteration over the resolved rules list) | Deterministic; mirrors the existing pattern in `_try_strategies` (declaration order). |

## 4. Config schema

### 4.1 Pydantic

Four new models in `packages/normalization/src/jobfitengine_normalization/config.py`:

```python
class EnumFieldFuzzy(BaseModel):
    """Field-level fuzzy knobs. None on a knob means 'inherit from global defaults'."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    max_l_dist: int | None = None
    min_length: int | None = None
    enabled: bool = True

    @field_validator("max_l_dist", "min_length")
    @classmethod
    def _non_negative(cls, v: int | None) -> int | None:
        if v is not None and v < 0:
            raise ValueError("must be >= 0")
        return v


class EnumKeyFuzzy(BaseModel):
    """Per-key override. min_length is intentionally absent — the gate is
    field-level only (see §3 decision 3); per-key short-string control is
    expressed via ``enabled: false``."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    max_l_dist: int | None = None
    enabled: bool = True

    @field_validator("max_l_dist")
    @classmethod
    def _non_negative(cls, v: int | None) -> int | None:
        if v is not None and v < 0:
            raise ValueError("must be >= 0")
        return v


class EnumKeyRule(BaseModel):
    """One source → canonical entry with optional override."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    canonical: str
    fuzzy: EnumKeyFuzzy | None = None


class EnumFieldMapping(BaseModel):
    """All mappings + field-level fuzzy defaults for one enum-mapped field."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    fuzzy: EnumFieldFuzzy | None = None
    mappings: dict[str, EnumKeyRule]

    @field_validator("mappings")
    @classmethod
    def _non_empty(cls, v: dict[str, EnumKeyRule]) -> dict[str, EnumKeyRule]:
        if not v:
            raise ValueError("mappings must declare at least one entry")
        return v
```

`FieldMappingConfig.enum_mappings` becomes `dict[str, EnumFieldMapping]` instead of today's `dict[str, dict[str, str]]`.

### 4.2 YAML form

```yaml
enum_mappings:
  employment_type:
    fuzzy: { max_l_dist: 1, min_length: 5 }
    mappings:
      Full-time: full_time
      Part-time: part_time
      Internship:
        canonical: internship
        fuzzy: { max_l_dist: 2 }       # override one knob; others inherit
      "PT":
        canonical: part_time
        fuzzy: { enabled: false }      # short key: exact only
```

Two YAML conveniences a loader pre-pass normalizes **before** Pydantic validation:

- **Per-key shorthand:** `Full-time: full_time` is rewritten to `Full-time: {canonical: full_time}`.
- Nothing else. The field-level shape (`fuzzy:` + `mappings:`) is the only accepted schema at that level.

### 4.3 Resolution chain

For each rule at config-load time:

```
rule.max_l_dist  = key.fuzzy.max_l_dist  ?? field.fuzzy.max_l_dist  ?? defaults.max_l_dist
rule.fuzzy_enabled = (field.fuzzy.enabled if field.fuzzy else True) AND
                     (key.fuzzy.enabled   if key.fuzzy   else True)
```

The field-level `min_length` (with fallback to `defaults.min_length`) is computed once for the matcher and stored separately from per-rule state — it gates the raw input, not individual rules.

`enabled` is the only knob that AND-composes (both must be true for fuzz to run on that rule). `max_l_dist` follows simple override-with-fallback.

## 5. Matching engine

> **Superseded (2026-05-31, M8):** normalization and the Levenshtein
> distance call now delegate to `jobfitengine_shared`
> (`FuzzyStringMatcher` / `bounded_distance`), and `source_lower` is now
> `source_normalized` (accent-folded). See
> `2026-05-31-shared-fuzzy-string-matching-design.md`. The engine's
> orchestration (exact-first, per-key overrides, min-length gate,
> tie-break) is unchanged.

New module `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`:

```python
@dataclass(frozen=True)
class EnumFuzzyDefaults:
    max_l_dist: int = 1
    min_length: int = 5


@dataclass(frozen=True)
class _ResolvedRule:
    source_lower: str    # mapping key, lowercased+stripped
    source_original: str # untouched key, used in provenance
    canonical: str
    max_l_dist: int
    fuzzy_enabled: bool


@dataclass(frozen=True)
class MatchResult:
    canonical: str
    source_key: str
    mode: Literal["exact", "fuzzy"]
    distance: int        # 0 for exact


class EnumFuzzyMatcher:
    def __init__(self, field: EnumFieldMapping, defaults: EnumFuzzyDefaults) -> None:
        self._rules: list[_ResolvedRule] = _bake(field, defaults)
        self._exact: dict[str, _ResolvedRule] = {r.source_lower: r for r in self._rules}
        # Field-level resolved min_length used to gate the fuzzy pass on the
        # raw input. Per-key min_length is intentionally unused at gate time
        # to keep the gate O(1) per match call.
        self._gate_min_length: int = (
            field.fuzzy.min_length if (field.fuzzy and field.fuzzy.min_length is not None)
            else defaults.min_length
        )

    def match(self, raw: str) -> MatchResult | None:
        candidate = raw.strip().lower()
        if not candidate:
            return None
        # Exact pass: case-insensitive lookup. Always runs; min_length gate
        # does NOT apply here — short keys can still match exactly.
        if (hit := self._exact.get(candidate)) is not None:
            return MatchResult(canonical=hit.canonical, source_key=hit.source_original,
                               mode="exact", distance=0)
        if len(candidate) < self._gate_min_length:
            return None
        best: tuple[int, _ResolvedRule] | None = None
        for rule in self._rules:
            if not rule.fuzzy_enabled:
                continue
            dist = Levenshtein.distance(
                candidate, rule.source_lower, score_cutoff=rule.max_l_dist + 1,
            )
            if dist > rule.max_l_dist:
                continue
            if best is None or dist < best[0]:
                best = (dist, rule)
        if best is None:
            return None
        dist, rule = best
        return MatchResult(canonical=rule.canonical, source_key=rule.source_original,
                           mode="fuzzy", distance=dist)
```

Key properties:

- **Exact pass first**, always. Short keys (`"PT"`) still resolve when raw input matches exactly.
- **Gate uses field-level `min_length`** only — the schema doesn't accept a per-key `min_length` (see §4.1). To suppress fuzz on a single short key, an author writes `fuzzy: {enabled: false}` on that key.
- **`score_cutoff = max_l_dist + 1`** short-circuits rapidfuzz: it returns the cutoff value (or higher) as soon as it knows the distance can't beat it, so far-apart keys cost ~O(min(len_a, len_b)) instead of O(len_a * len_b).
- **Tie-break:** first declared rule wins via stable iteration over `self._rules`.

## 6. Wiring

### 6.1 `extractors/enum_mapping.py`

```python
class EnumMappingExtractor:
    name = "enum_mapping"

    def __init__(self, matcher: EnumFuzzyMatcher) -> None:
        self._matcher = matcher

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="enum_mapping strategy requires 'path'")
        raw = _resolve_path(spec.path, ctx)
        if raw is None:
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=spec.path)
        if not isinstance(raw, str):
            return ExtractionResult(
                found=False, strategy=self.name, source_path=spec.path,
                error=f"enum_mapping expects str at {spec.path!r}, "
                      f"got {type(raw).__name__}",
            )
        match = self._matcher.match(raw)
        if match is None:
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=f"enum_mapping:{spec.path}")
        suffix = "exact" if match.mode == "exact" else f"fuzzy:dist={match.distance}"
        return ExtractionResult(
            found=True,
            raw_value=match.canonical,
            strategy=self.name,
            source_path=f"enum_mapping[{suffix}]:{spec.path}",
        )
```

### 6.2 `pipeline.py`

`NormalizationPipeline` gains an optional constructor arg and builds one matcher per enum-mapped field per `run()`:

```python
class NormalizationPipeline:
    def __init__(
        self, *,
        normalizer_version: str,
        enum_fuzzy_defaults: EnumFuzzyDefaults | None = None,
    ) -> None:
        self._version = normalizer_version
        self._enum_defaults = enum_fuzzy_defaults or EnumFuzzyDefaults()
        # ... existing self._strategies dict ...

    def run(self, *, envelope, config) -> NormalizedJobVersion:
        matchers: dict[str, EnumFuzzyMatcher] = {
            field: EnumFuzzyMatcher(mapping, self._enum_defaults)
            for field, mapping in config.enum_mappings.items()
        }
        enum_extractors = {
            field: EnumMappingExtractor(m) for field, m in matchers.items()
        }
        # ... existing field loop, but call _apply_enum_mapping with matcher ...
```

The post-extraction canonicalization shim becomes:

```python
@staticmethod
def _apply_enum_mapping(
    result: ExtractionResult, *, matcher: EnumFuzzyMatcher,
) -> ExtractionResult:
    if not isinstance(result.raw_value, str):
        return result
    m = matcher.match(result.raw_value)
    if m is None:
        return result
    suffix = "exact" if m.mode == "exact" else f"fuzzy:dist={m.distance}"
    return ExtractionResult(
        found=True,
        raw_value=m.canonical,
        strategy=f"{result.strategy}+enum_mapping[{suffix}]",
        source_path=result.source_path,
    )
```

### 6.3 API layer (`apps/api`)

`apps/api/app/core/config.py`:

```python
normalization_fuzzy_max_l_dist: int = 1
normalization_fuzzy_min_length: int = 5
```

`apps/api/app/services/normalization/factories.py`:

```python
from jobfitengine_normalization.extractors.enum_fuzzy import EnumFuzzyDefaults

pipeline = NormalizationPipeline(
    normalizer_version=...,
    enum_fuzzy_defaults=EnumFuzzyDefaults(
        max_l_dist=settings.normalization_fuzzy_max_l_dist,
        min_length=settings.normalization_fuzzy_min_length,
    ),
)
```

`scripts/run_normalization_demo.py` follows the same pattern (reads from a local `Settings()` or env directly).

### 6.4 `.env-example`

```
# Normalization
# Fuzzy enum-mapping defaults (rapidfuzz Levenshtein distance).
# Per-field/per-key overrides live in portals.yml under enum_mappings.<field>.fuzzy.
NORMALIZATION_FUZZY_MAX_L_DIST=1
NORMALIZATION_FUZZY_MIN_LENGTH=5
```

## 7. Portal config migration

Every `enum_mappings.<field>` block in `config/portals.example.yml` is rewritten from the flat shorthand to the new schema. The seven portals currently affected:

- `weworkremotely` — `employment_type`
- `remotive` — `employment_type`
- `lever-palantir` — `employment_type`
- `ashby-demo` — `employment_type`, `contract_term` (where present)
- `workew` — `employment_type`
- `actiris-brussels` — `employment_type`, `contract_term`
- `realworkfromanywhere` — `employment_type`

Default migration (no field-level overrides; rely on `.env` defaults):

```yaml
enum_mappings:
  employment_type:
    mappings:
      Full-time: full_time
      Part-time: part_time
      Contract:  contract
      Intern:    internship
      Internship: internship
```

No per-key overrides are added during the migration. Existing canonical vocabularies are uniformly long-ish; tighter or looser rules can be layered on after the goldens re-baseline.

## 8. Provenance changes

`extraction_metadata.<field>.source_path` strings change in two ways:

| Before | After |
|---|---|
| `enum_mapping[exact]:raw.commitment` | `enum_mapping[exact]:raw.commitment` (unchanged) |
| `enum_mapping[fuzzy:95]:raw.commitment` | `enum_mapping[fuzzy:dist=1]:raw.commitment` |
| `enum_mapping:raw.commitment` (miss case) | `enum_mapping:raw.commitment` (unchanged) |
| n/a (post-step was exact-only) | `regex+enum_mapping[fuzzy:dist=1]` etc. |

The seven per-portal golden fixtures under `packages/normalization/tests/fixtures/golden/` re-baseline as part of the migration. Each golden update is a discrete commit so the diff is reviewable.

## 9. Error handling

| Condition | Behavior |
|---|---|
| `enum_mappings.<field>` missing `mappings:` key | `ConfigValidationError` at load time (Pydantic `extra="forbid"` + required field) |
| `mappings:` declared but empty | `ConfigValidationError` via custom validator |
| `max_l_dist < 0` (field or key level) or `min_length < 0` (field level) | `ConfigValidationError` via custom validator |
| Per-key `fuzzy: {min_length: ...}` | `ConfigValidationError` — per-key schema rejects `min_length` via `extra="forbid"` |
| Old flat shorthand at field level (`enum_mappings.<field>: {src: canonical}`) | `ConfigValidationError` (Pydantic rejects `dict[str, str]` for `EnumFieldMapping`) |
| `EnumFuzzyDefaults` not passed to pipeline | `EnumFuzzyDefaults()` defaults (1 / 5) — ad-hoc constructions and tests still work |
| Raw value is `None` | matcher returns `None`; extractor records `found=False` (unchanged surface) |
| Raw value is not `str` | extractor records `error="enum_mapping expects str..."` (unchanged) |
| Raw value is empty/whitespace | matcher returns `None` → `found=False` |
| No rule within `max_l_dist` | matcher returns `None` → `found=False` |
| Ties in distance | first declared rule wins (stable iteration) |

No runtime errors are added: bad config fails fast at load; bad input falls through to the existing iterative-fallback loop.

## 10. Testing

### 10.1 Unit tests — matcher (`test_enum_fuzzy_matcher.py`, new)

- `test_exact_match_returns_exact_mode`
- `test_case_insensitive_exact_match`
- `test_fuzzy_match_within_distance` — `"Full-tyme"` (dist=1) matches `Full-time` with `max_l_dist=1`
- `test_fuzzy_miss_beyond_distance` — `"Fl-tme"` (dist=3) misses with `max_l_dist=1`
- `test_min_length_blocks_short_input_from_fuzzy` — input len < min_length, fuzz disabled
- `test_min_length_does_not_block_exact_match` — exact lookup for `"PT"` still works
- `test_field_default_max_l_dist_used` — field declares `fuzzy: {max_l_dist: 2}`, beats global default of 1
- `test_per_key_override_loosens` — one key declares `fuzzy: {max_l_dist: 3}`, beats field default
- `test_per_key_override_disables` — `fuzzy: {enabled: false}` on a key forces exact-only for that key
- `test_field_disables_fuzz_for_all_keys` — `fuzzy: {enabled: false}` at field level
- `test_tie_break_first_declared_wins`
- `test_max_l_dist_zero_is_exact_only` — `max_l_dist: 0` rejects every non-exact candidate

### 10.2 Unit tests — config loader (`test_config.py`, extended)

- `test_field_must_declare_mappings_key` — old flat shorthand raises `ConfigValidationError`
- `test_per_key_shorthand_normalized_to_canonical` — `Key: canonical` and `Key: {canonical: canonical}` produce equivalent models
- `test_negative_max_l_dist_rejected_at_field_level`
- `test_negative_max_l_dist_rejected_at_key_level`
- `test_negative_min_length_rejected` — field-level only (key-level has no `min_length`)
- `test_per_key_min_length_is_rejected` — `mappings.Foo.fuzzy.min_length` raises (key-level `extra="forbid"` catches it)
- `test_empty_mappings_rejected`
- `test_unknown_keys_in_fuzzy_block_rejected` — `extra="forbid"` enforcement

### 10.3 Unit tests — extractor (`test_extractor_enum_mapping.py`, updated)

The four existing tests get rewritten against the new constructor signature (`EnumMappingExtractor(matcher)`). One new test:

- `test_source_path_reflects_fuzzy_distance` — verifies `enum_mapping[fuzzy:dist=1]:raw.commitment` shape

### 10.4 Pipeline tests

- `test_post_extraction_canonicalization_is_fuzzy` (new in `test_pipeline_smoke.py` or similar) — regex strategy emits `"Full-tyme"`, post-step canonicalizes via fuzzy match. Validates §6.2 unification.
- Seven per-portal goldens re-baseline (`test_pipeline_per_portal_golden.py`) — single commit per portal.
- Existing `test_pipeline_per_portal.py` continues to pass without changes (its assertions are on canonical values, not source-path strings).

### 10.5 Integration test

No changes to `tests/integration/test_normalization_e2e.py`. It exercises a real pipeline run constructed via the factory, which already pulls defaults from `Settings`.

## 11. Non-goals

- Introducing `fuzzysearch` or any other fuzz library. Brainstorming converged on rapidfuzz's `Levenshtein.distance` as sufficient.
- Substring fuzzy matching (e.g. extracting `"remote"` from `"I prefer working remotely"`). Full-string Levenshtein is the chosen semantic.
- Embedding-based or learned matching.
- Per-portal global fuzz policy outside `enum_mappings.<field>.fuzzy`.
- Generalizing the matcher to non-enum string canonicalization (skills taxonomy, etc.) — separately tracked.

## 12. Definition of done

- `EnumFuzzyConfig`, `EnumKeyRule`, `EnumFieldMapping` Pydantic models land in `config.py`; loader rejects the flat shorthand at field level and accepts the per-key shorthand.
- `EnumFuzzyMatcher` + `EnumFuzzyDefaults` + `MatchResult` land in `extractors/enum_fuzzy.py`.
- `EnumMappingExtractor` consumes a matcher in its constructor; the `__init__(mappings, fuzzy_threshold)` signature is gone.
- `NormalizationPipeline` accepts `enum_fuzzy_defaults`; `_apply_enum_mapping` uses the matcher.
- `apps/api` `Settings` gains `normalization_fuzzy_max_l_dist` and `normalization_fuzzy_min_length`; the factory wires them through; `.env-example` documents them.
- Seven `config/portals.example.yml` blocks migrated to the new schema; seven goldens re-baselined.
- `make test-normalization` and `make lint-normalization` pass.
- `docs/components/normalization/README.md` updated: link to this spec under the iterations table; note the new `.env` knobs in the developer workflow section.
