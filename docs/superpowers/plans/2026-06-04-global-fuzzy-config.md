# Global Fuzzy-Matching Configuration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace per-portal/per-field fuzzy configuration and the hardcoded title-dedup threshold with three global env vars (`FUZZY_TITLE_THRESHOLD`, `FUZZY_ENUM_MAX_DIST`, `FUZZY_MIN_LENGTH`), preserving both matching modes.

**Architecture:** `jobfitengine_shared.fuzzy` stays env-free and exposes the matcher primitives. The API `Settings` singleton owns the three knobs; the normalization and dedup Celery tasks read them and inject value objects (`EnumFuzzyDefaults` for enum matching, `threshold`+`min_length` for the title tier). Per-field/per-key YAML fuzzy controls are deleted.

**Tech Stack:** Python 3.12, rapidfuzz (Levenshtein), Pydantic v2 / pydantic-settings, pytest.

**Spec:** `docs/superpowers/specs/2026-06-04-fuzzy-matching-global-config-design.md`

**Test execution note:** Per `AGENTS.md`, tests run in the docker test environment (`make test` runs the full suite). Targeted `pytest <path>` commands are shown per task; run them inside that environment.

**Branch:** `feature/M10-global-fuzzy-config` (already created; spec already committed).

---

## File Structure

| File | Change | Responsibility after change |
|---|---|---|
| `packages/shared/src/jobfitengine_shared/fuzzy.py` | Modify | Matcher primitives + canonical default constants. No consumer-specific presets. |
| `packages/shared/tests/test_fuzzy.py` | Modify | Test primitives via inline `FuzzyConfig`, not deleted presets. |
| `packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py` | Modify | Normalize + score titles; matcher built with default config. |
| `packages/normalization/src/.../extractors/enum_fuzzy.py` | Modify | Global-only enum matcher; no per-field/per-key resolution. |
| `packages/normalization/tests/test_enum_fuzzy_matcher.py` | Modify | Global-defaults behavior only. |
| `packages/normalization/src/.../config.py` | Modify | Mapping schema without any `fuzzy:` knobs. |
| `packages/normalization/tests/test_config.py` | Modify | Drop fuzzy-schema tests; assert `fuzzy:` is rejected. |
| `apps/api/app/core/config.py` | Modify | Three `FUZZY_*` settings fields. |
| `apps/api/app/workers/normalization_tasks.py` | Modify | Build `EnumFuzzyDefaults` from new field names. |
| `apps/api/app/services/deduplication/matchers.py` | Modify | `FuzzyTitleTier(threshold, min_length)` + length gate. |
| `apps/api/app/workers/dedup_tasks.py` | Modify | Inject matcher built from settings. |
| `apps/api/tests/...` (new) | Create | Settings + FuzzyTitleTier tests. |
| `.env-example` | Modify | Three `FUZZY_*` vars. |
| `config/portals-yml-reference.md`, `docs/components/normalization/README.md` | Modify | Remove `fuzzy:` block docs. |

---

## Task 1: Remove consumer-specific presets from shared `fuzzy.py`

Deleting `TITLE_FUZZY_CONFIG`/`ENUM_FUZZY_CONFIG` has three importers (`fuzzy_title.py`, `enum_fuzzy.py`, `test_fuzzy.py`). All change in this one task so no intermediate broken state exists. Both `_MATCHER` instances only use `.normalize()`, whose behavior comes from the (identical) default `case_sensitive=False, fold_accents=True, collapse_ws=True`.

**Files:**
- Modify: `packages/shared/src/jobfitengine_shared/fuzzy.py:53-59`
- Modify: `packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py:9-14`
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py:14-28`
- Test: `packages/shared/tests/test_fuzzy.py`

- [ ] **Step 1: Update `test_fuzzy.py` to drop the preset tests and use inline configs**

Replace the import block (lines 6-17) so it no longer imports `ENUM_FUZZY_CONFIG`/`TITLE_FUZZY_CONFIG`:

```python
from jobfitengine_shared.fuzzy import (
    DEFAULT_MAX_EDIT_DISTANCE,
    DEFAULT_MIN_LENGTH,
    DEFAULT_SIMILARITY_THRESHOLD,
    FuzzyConfig,
    FuzzyStringMatcher,
    bounded_distance,
    similarity_score,
)
```

Delete `test_title_preset` and `test_enum_preset` entirely.

Define two module-level helper configs near the top (after imports) to keep the matcher tests expressive:

```python
_TITLE_CFG = FuzzyConfig(threshold=90, min_length=0)
_ENUM_CFG = FuzzyConfig(max_edit_distance=1, min_length=5)
```

Then replace every `FuzzyStringMatcher(TITLE_FUZZY_CONFIG)` with `FuzzyStringMatcher(_TITLE_CFG)` and every `FuzzyStringMatcher(ENUM_FUZZY_CONFIG)` with `FuzzyStringMatcher(_ENUM_CFG)` (the matcher-behavior tests from line ~98 onward). Their assertions are unchanged.

- [ ] **Step 2: Run the test file to confirm it fails on the deleted imports**

Run: `pytest packages/shared/tests/test_fuzzy.py -q`
Expected: collection error / ImportError — the source still exports the presets the test no longer imports is fine, but the two deleted tests must be gone. Actually the failure here is that nothing fails yet (presets still exist). Re-run after Step 3. Proceed.

- [ ] **Step 3: Delete the presets from `fuzzy.py`**

In `packages/shared/src/jobfitengine_shared/fuzzy.py`, replace lines 53-59:

```python
DEFAULT_FUZZY_CONFIG = FuzzyConfig()
TITLE_FUZZY_CONFIG = FuzzyConfig(
    threshold=DEFAULT_SIMILARITY_THRESHOLD, min_length=0,
)
ENUM_FUZZY_CONFIG = FuzzyConfig(
    max_edit_distance=DEFAULT_MAX_EDIT_DISTANCE, min_length=DEFAULT_MIN_LENGTH,
)
```

with:

```python
DEFAULT_FUZZY_CONFIG = FuzzyConfig()
```

- [ ] **Step 4: Update `fuzzy_title.py` to use the default matcher**

Replace lines 9-14:

```python
from jobfitengine_shared.fuzzy import (
    TITLE_FUZZY_CONFIG,
    FuzzyStringMatcher,
)

_MATCHER = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)
```

with:

```python
from jobfitengine_shared.fuzzy import FuzzyStringMatcher

_MATCHER = FuzzyStringMatcher()
```

- [ ] **Step 5: Update `enum_fuzzy.py` import + `_MATCHER`**

In `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`, change the import block (lines 14-20) from:

```python
from jobfitengine_shared.fuzzy import (
    DEFAULT_MAX_EDIT_DISTANCE,
    DEFAULT_MIN_LENGTH,
    ENUM_FUZZY_CONFIG,
    FuzzyStringMatcher,
    bounded_distance,
)
```

to:

```python
from jobfitengine_shared.fuzzy import (
    DEFAULT_MAX_EDIT_DISTANCE,
    DEFAULT_MIN_LENGTH,
    FuzzyStringMatcher,
    bounded_distance,
)
```

and line 28 from `_MATCHER = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)` to `_MATCHER = FuzzyStringMatcher()`.

- [ ] **Step 6: Run the affected test suites**

Run: `pytest packages/shared/tests/test_fuzzy.py packages/deduplication packages/normalization/tests/test_enum_fuzzy_matcher.py -q`
Expected: PASS. (`enum_fuzzy.py` still has its per-field logic — untouched here — so its tests still pass.)

- [ ] **Step 7: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/fuzzy.py \
        packages/shared/tests/test_fuzzy.py \
        packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py \
        packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py
git commit -m "Fuzzy config (M10): drop consumer-specific presets from shared fuzzy"
```

---

## Task 2: Strip per-field/per-key resolution from the enum matcher

`EnumFuzzyMatcher` stops reading `field.fuzzy` / `rule.fuzzy`; every rule uses the global `defaults.max_l_dist`, and the gate uses `defaults.min_length`. `EnumFieldMapping` still *carries* a `fuzzy` field at this point (removed in Task 3) — that's fine, it's just ignored.

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py:52-177`
- Test: `packages/normalization/tests/test_enum_fuzzy_matcher.py`

- [ ] **Step 1: Rewrite the enum-matcher tests for global-only behavior**

Replace the entire body of `packages/normalization/tests/test_enum_fuzzy_matcher.py` below the imports (keep the imports at lines 1-10) with the following. This deletes the per-field/per-key tests (`_mapping_with_fuzzy`, `test_field_default_max_l_dist_used_when_global_smaller`, `test_per_key_override_*`, `test_field_disables_fuzz_for_all_keys`) and re-expresses the surviving behavior through `EnumFuzzyDefaults`:

```python
def test_defaults_are_one_and_five() -> None:
    defaults = EnumFuzzyDefaults()
    assert defaults.max_l_dist == 1
    assert defaults.min_length == 5


def test_defaults_are_frozen() -> None:
    import dataclasses
    defaults = EnumFuzzyDefaults()
    try:
        defaults.max_l_dist = 2  # type: ignore[misc]
    except dataclasses.FrozenInstanceError:
        return
    raise AssertionError("EnumFuzzyDefaults should be frozen")


def test_negative_defaults_rejected() -> None:
    with pytest.raises(ValueError):
        EnumFuzzyDefaults(max_l_dist=-1)
    with pytest.raises(ValueError):
        EnumFuzzyDefaults(min_length=-1)


def _mapping(**entries: str) -> EnumFieldMapping:
    return EnumFieldMapping.model_validate({"mappings": entries})


def test_exact_match_lowercase() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    result = matcher.match("full-time")
    assert result == MatchResult(
        canonical="full_time", source_key="Full-time", mode="exact", distance=0,
    )


def test_exact_match_preserves_original_key_in_provenance() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"TELECOMMUTE": "remote"}), EnumFuzzyDefaults())
    result = matcher.match("telecommute")
    assert result is not None
    assert result.source_key == "TELECOMMUTE"


def test_exact_match_ignores_surrounding_whitespace() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    result = matcher.match("  Full-time  ")
    assert result is not None
    assert result.canonical == "full_time"


def test_empty_input_returns_none() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    assert matcher.match("") is None
    assert matcher.match("   ") is None


def test_no_match_returns_none() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    assert matcher.match("permanent") is None


def test_exact_match_works_for_short_keys_below_min_length() -> None:
    """min_length gates fuzzy, NOT exact. 'PT' (len 2) still matches exactly."""
    matcher = EnumFuzzyMatcher(_mapping(PT="part_time"), EnumFuzzyDefaults())
    result = matcher.match("PT")
    assert result is not None
    assert result.mode == "exact"


def test_fuzzy_match_within_global_max_l_dist() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    result = matcher.match("Full-tyme")  # one substitution, len 9 >= 5
    assert result is not None
    assert result.mode == "fuzzy"
    assert result.distance == 1
    assert result.canonical == "full_time"


def test_fuzzy_miss_beyond_global_max_l_dist() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    assert matcher.match("Fll-tymee") is None  # distance 2 > default 1


def test_min_length_blocks_fuzzy_for_short_input() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"part_time": "part_time"}), EnumFuzzyDefaults())
    assert matcher.match("part") is None            # len 4 < 5, gated
    assert matcher.match("part_time") is not None   # exact still works


def test_min_length_uses_global_default() -> None:
    matcher = EnumFuzzyMatcher(
        _mapping(**{"abcdefghi": "x"}),
        EnumFuzzyDefaults(max_l_dist=1, min_length=7),
    )
    assert matcher.match("abcdef") is None          # len 6 < 7, gated
    assert matcher.match("abcdefXhi") is not None    # len 9, distance 1, allowed


def test_global_max_l_dist_zero_is_exact_only() -> None:
    matcher = EnumFuzzyMatcher(
        _mapping(**{"Full-time": "full_time"}),
        EnumFuzzyDefaults(max_l_dist=0, min_length=4),
    )
    assert matcher.match("Full-time") is not None
    assert matcher.match("Full-tyme") is None


def test_tie_break_prefers_first_declared_rule() -> None:
    field = EnumFieldMapping.model_validate({
        "mappings": {
            "abcde": {"canonical": "first"},
            "abxde": {"canonical": "second"},
        },
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults(max_l_dist=2, min_length=4))
    result = matcher.match("abqde")  # distance 1 from both
    assert result is not None
    assert result.canonical == "first"


def test_lower_distance_wins_over_first_declared() -> None:
    field = EnumFieldMapping.model_validate({
        "mappings": {
            "alpha":  {"canonical": "first"},   # distance 2 from "alphaxy"
            "alphax": {"canonical": "second"},  # distance 1 from "alphaxy"
        },
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults(max_l_dist=3, min_length=4))
    result = matcher.match("alphaxy")
    assert result is not None
    assert result.canonical == "second"
    assert result.distance == 1


def test_accented_input_matches_ascii_key_exactly() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"remote": "remote"}), EnumFuzzyDefaults())
    result = matcher.match("rémote")  # folds to "remote" -> exact
    assert result is not None
    assert result.mode == "exact"
    assert result.canonical == "remote"


def test_internal_whitespace_collapsed_before_match() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"full time": "full_time"}), EnumFuzzyDefaults())
    result = matcher.match("full   time")  # collapses to "full time" -> exact
    assert result is not None
    assert result.canonical == "full_time"


def test_duplicate_source_keys_that_normalize_identically_raise() -> None:
    field = EnumFieldMapping.model_validate({
        "mappings": {
            "Resume": {"canonical": "resume"},
            "résumé": {"canonical": "resume"},
        }
    })
    with pytest.raises(ValueError, match="normalize"):
        EnumFuzzyMatcher(field, EnumFuzzyDefaults())


def test_duplicate_source_keys_with_different_canonicals_raise() -> None:
    field = EnumFieldMapping.model_validate({
        "mappings": {
            "Full Time": {"canonical": "full_time"},
            "full  time": {"canonical": "permanent"},
        }
    })
    with pytest.raises(ValueError, match="normalize"):
        EnumFuzzyMatcher(field, EnumFuzzyDefaults())
```

- [ ] **Step 2: Run the rewritten tests to verify they fail against the current per-field implementation**

Run: `pytest packages/normalization/tests/test_enum_fuzzy_matcher.py -q`
Expected: PASS for most, but the new global-only tests assume the matcher reads `defaults.max_l_dist`. The current code already does for non-overridden fields, so this may already pass. The discriminating failure appears once Step 3 removes the override fields. Proceed to Step 3.

- [ ] **Step 3: Rewrite `enum_fuzzy.py` matcher internals**

Replace everything from line 52 (`@dataclass ... _ResolvedRule`) through the end of the file (line 177) with:

```python
@dataclass(frozen=True, slots=True)
class _ResolvedRule:
    source_normalized: str
    source_original: str
    canonical: str


@dataclass(frozen=True, slots=True)
class MatchResult:
    canonical: str
    source_key: str
    mode: Literal["exact", "fuzzy"]
    distance: int


def _resolve_rules(field: EnumFieldMapping) -> list[_ResolvedRule]:
    """Normalize each source key into one rule; reject collisions.

    Raises ``ValueError`` when two source keys normalize to the same string —
    a configuration error that would otherwise silently drop one mapping.
    """
    seen: dict[str, str] = {}  # normalized key -> original source
    rules: list[_ResolvedRule] = []
    for source, rule in field.mappings.items():
        normalized = _MATCHER.normalize(source)
        if normalized in seen:
            raise ValueError(
                f"Source keys {seen[normalized]!r} and {source!r} both normalize to "
                f"{normalized!r}; deduplicate or disambiguate the mapping."
            )
        seen[normalized] = source
        rules.append(_ResolvedRule(
            source_normalized=normalized,
            source_original=source,
            canonical=rule.canonical,
        ))
    return rules


class EnumFuzzyMatcher:
    """Resolve a raw string to a canonical enum value, exact first then fuzzy.

    Fuzziness is global: every rule shares ``defaults.max_l_dist`` and the
    ``defaults.min_length`` gate. There is no per-field or per-key tuning.
    """

    __slots__ = ("_rules", "_exact", "_max_l_dist", "_gate_min_length")

    def __init__(self, field: EnumFieldMapping, defaults: EnumFuzzyDefaults) -> None:
        self._rules: list[_ResolvedRule] = _resolve_rules(field)
        self._exact: dict[str, _ResolvedRule] = {
            rule.source_normalized: rule for rule in self._rules
        }
        self._max_l_dist: int = defaults.max_l_dist
        self._gate_min_length: int = defaults.min_length

    def match(self, raw: str) -> MatchResult | None:
        candidate = _MATCHER.normalize(raw)
        if not candidate:
            return None
        hit = self._exact.get(candidate)
        if hit is not None:
            result = MatchResult(
                canonical=hit.canonical,
                source_key=hit.source_original,
                mode="exact",
                distance=0,
            )
            _log.trace("enum exact match", input=raw, canonical=result.canonical)
            return result
        if len(candidate) < self._gate_min_length:
            _log.trace("enum match failed", input=raw)
            return None
        best = self._best_fuzzy(candidate)
        if best is None:
            _log.trace("enum match failed", input=raw)
            return None
        distance, rule = best
        result = MatchResult(
            canonical=rule.canonical,
            source_key=rule.source_original,
            mode="fuzzy",
            distance=distance,
        )
        _log.trace("enum fuzzy match", input=raw, canonical=result.canonical, distance=distance)
        return result

    def _best_fuzzy(self, candidate: str) -> tuple[int, _ResolvedRule] | None:
        """Walk rules; return (distance, rule) with the minimum distance.

        Ties resolve to the first-declared rule via the stable iteration
        order of self._rules.
        """
        best: tuple[int, _ResolvedRule] | None = None
        for rule in self._rules:
            distance = bounded_distance(
                candidate, rule.source_normalized, max_distance=self._max_l_dist,
            )
            if distance > self._max_l_dist:
                continue
            if best is None or distance < best[0]:
                best = (distance, rule)
        return best
```

Also delete the now-unused `_resolve_min_length` helper (it was between `_resolve_rules` and `EnumFuzzyMatcher` in the original; the replacement above already omits it).

Update the module docstring (lines 1-7) to drop the `EnumFuzzyDefaults` mention of per-field rules — replace "plus a global EnumFuzzyDefaults, then answers" with "using a global EnumFuzzyDefaults, then answers". Leave the `EnumFuzzyDefaults` class (lines 31-49) unchanged except its docstring env references are updated in Task 4.

- [ ] **Step 4: Run tests**

Run: `pytest packages/normalization/tests/test_enum_fuzzy_matcher.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py \
        packages/normalization/tests/test_enum_fuzzy_matcher.py
git commit -m "Fuzzy config (M10): enum matcher uses global defaults only"
```

---

## Task 3: Remove the `fuzzy:` schema from the normalization config

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/config.py:55-141`
- Test: `packages/normalization/tests/test_config.py`

- [ ] **Step 1: Rewrite the fuzzy-schema tests in `test_config.py`**

In `packages/normalization/tests/test_config.py`:

(a) Replace the import block (lines 11-17) so the deleted classes are no longer imported:

```python
from jobfitengine_normalization.config import (
    EnumFieldMapping,
    EnumKeyRule,
    FieldMappingConfig,
)
```

(b) DELETE the six fuzzy-schema test functions at lines 77-114:
`test_enum_field_fuzzy_defaults_are_none_meaning_inherit`,
`test_enum_field_fuzzy_rejects_negative_max_l_dist`,
`test_enum_field_fuzzy_rejects_negative_min_length`,
`test_enum_key_fuzzy_rejects_min_length_via_extra_forbid`,
`test_enum_key_fuzzy_accepts_max_l_dist_and_enabled`,
`test_enum_key_rule_accepts_fuzzy_override`.
Keep `test_enum_key_rule_requires_canonical` (105-107) — `EnumKeyRule` still requires `canonical`.

(c) Replace `test_enum_field_mapping_requires_mappings_key` (lines 117-119) — its old input `{"fuzzy": {"max_l_dist": 1}}` no longer raises a "mappings" error under the new validator — with:

```python
def test_enum_field_mapping_requires_mappings_key() -> None:
    with pytest.raises(ValidationError, match="mappings"):
        EnumFieldMapping.model_validate({})  # empty -> "mappings must declare at least one entry"


def test_field_level_fuzzy_block_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EnumFieldMapping.model_validate({
            "fuzzy": {"max_l_dist": 2},
            "mappings": {"TELECOMMUTE": "remote"},
        })


def test_per_key_fuzzy_override_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EnumFieldMapping.model_validate({
            "mappings": {"Hybrid": {"canonical": "hybrid", "fuzzy": {"max_l_dist": 1}}},
        })


def test_plain_mapping_still_loads() -> None:
    m = EnumFieldMapping.model_validate({"mappings": {"TELECOMMUTE": "remote"}})
    assert m.mappings["TELECOMMUTE"].canonical == "remote"
```

- [ ] **Step 2: Run to confirm the new rejection tests fail (schema still accepts `fuzzy:`)**

Run: `pytest packages/normalization/tests/test_config.py -q -k fuzzy`
Expected: FAIL — `EnumFieldMapping` currently accepts `fuzzy:`, so `pytest.raises` does not trigger.

- [ ] **Step 3: Delete the fuzzy schema classes and fields**

In `packages/normalization/src/jobfitengine_normalization/config.py`:

Delete `EnumFieldFuzzy` (lines 55-69) and `EnumKeyFuzzy` (lines 72-88) entirely.

Replace `EnumKeyRule` (lines 91-97) with:

```python
class EnumKeyRule(BaseModel):
    """One source → canonical entry."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    canonical: str
```

In `EnumFieldMapping` (lines 100-141): remove the `fuzzy: EnumFieldFuzzy | None = None` field (line 105), and replace the `_accept_legacy_flat` validator (lines 108-119) with:

```python
    @model_validator(mode="before")
    @classmethod
    def _accept_legacy_flat(cls, v: Any) -> Any:
        """Rewrite a flat ``{source: canonical}`` block to ``{mappings: {…}}``.

        A dict without a ``mappings`` key is treated as a legacy flat mapping
        block and promoted automatically.
        """
        if isinstance(v, dict) and "mappings" not in v:
            return {"mappings": v}
        return v
```

Leave `_normalize_shorthand` and `_non_empty` unchanged. Update the `EnumFieldMapping` docstring (line 101) from "All mappings + field-level fuzzy defaults for one enum-mapped field." to "All source→canonical mappings for one enum-mapped field."

- [ ] **Step 4: Run config + pipeline tests**

Run: `pytest packages/normalization/tests/test_config.py packages/normalization/tests/test_pipeline_smoke.py packages/normalization/tests/test_pipeline_post_extraction_canonicalization.py -q`
Expected: PASS. If a pipeline test fixture declares a `fuzzy:` block, remove that block from the fixture (it is no longer valid) — the matching behavior is now governed by `EnumFuzzyDefaults`.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/config.py \
        packages/normalization/tests/test_config.py
git commit -m "Fuzzy config (M10): remove per-field/per-key fuzzy from config schema"
```

---

## Task 4: Three `FUZZY_*` settings + normalization wiring

**Files:**
- Modify: `apps/api/app/core/config.py:48-49`
- Modify: `apps/api/app/workers/normalization_tasks.py:111-114`
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py:32-42` (docstring only)
- Test: `apps/api/tests/test_fuzzy_settings.py` (create)

- [ ] **Step 1: Write the settings test**

Create `apps/api/tests/test_fuzzy_settings.py`:

```python
from __future__ import annotations

from app.core.config import Settings


def test_fuzzy_defaults() -> None:
    s = Settings()
    assert s.fuzzy_title_threshold == 90
    assert s.fuzzy_enum_max_dist == 1
    assert s.fuzzy_min_length == 5


def test_fuzzy_env_override(monkeypatch) -> None:
    monkeypatch.setenv("FUZZY_TITLE_THRESHOLD", "85")
    monkeypatch.setenv("FUZZY_ENUM_MAX_DIST", "2")
    monkeypatch.setenv("FUZZY_MIN_LENGTH", "3")
    s = Settings()
    assert s.fuzzy_title_threshold == 85
    assert s.fuzzy_enum_max_dist == 2
    assert s.fuzzy_min_length == 3
```

- [ ] **Step 2: Run to confirm failure**

Run: `pytest apps/api/tests/test_fuzzy_settings.py -q`
Expected: FAIL — `Settings` has no `fuzzy_title_threshold` attribute.

- [ ] **Step 3: Replace the settings fields**

In `apps/api/app/core/config.py`, replace lines 48-49:

```python
    normalization_fuzzy_max_l_dist: int = Field(default=1, ge=0)
    normalization_fuzzy_min_length: int = Field(default=5, ge=0)
```

with:

```python
    # Fuzzy matching — global; applies to enum normalization and title dedup.
    fuzzy_title_threshold: int = Field(default=90, ge=0, le=100)
    fuzzy_enum_max_dist: int = Field(default=1, ge=0)
    fuzzy_min_length: int = Field(default=5, ge=0)
```

- [ ] **Step 4: Update the normalization task to the new field names**

In `apps/api/app/workers/normalization_tasks.py`, replace lines 111-114:

```python
                enum_fuzzy_defaults=EnumFuzzyDefaults(
                    max_l_dist=settings.normalization_fuzzy_max_l_dist,
                    min_length=settings.normalization_fuzzy_min_length,
                ),
```

with:

```python
                enum_fuzzy_defaults=EnumFuzzyDefaults(
                    max_l_dist=settings.fuzzy_enum_max_dist,
                    min_length=settings.fuzzy_min_length,
                ),
```

- [ ] **Step 5: Update the `EnumFuzzyDefaults` docstring env reference**

In `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`, in the `EnumFuzzyDefaults` docstring, replace `reads NORMALIZATION_FUZZY_MAX_L_DIST` / `and NORMALIZATION_FUZZY_MIN_LENGTH` with `reads FUZZY_ENUM_MAX_DIST` / `and FUZZY_MIN_LENGTH`.

- [ ] **Step 6: Run tests**

Run: `pytest apps/api/tests/test_fuzzy_settings.py -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/core/config.py \
        apps/api/app/workers/normalization_tasks.py \
        apps/api/tests/test_fuzzy_settings.py \
        packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py
git commit -m "Fuzzy config (M10): three FUZZY_* settings + normalization wiring"
```

---

## Task 5: Title tier length gate + settings injection

**Files:**
- Modify: `apps/api/app/services/deduplication/matchers.py:24-25,124-190`
- Modify: `apps/api/app/workers/dedup_tasks.py:24-26,71`
- Test: `apps/api/tests/test_fuzzy_title_tier.py` (create)

- [ ] **Step 1: Write the title-tier unit test (pure, no DB)**

The tier's length gate and threshold are exercised through small fakes for `version`, `candidate_version`, `job`, and `session`. Create `apps/api/tests/test_fuzzy_title_tier.py`:

```python
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from app.services.deduplication.matchers import FuzzyTitleTier


@dataclass
class _Loc:
    is_primary: bool = True
    country_iso2: str | None = "US"


@dataclass
class _Version:
    title: str
    job_id: uuid.UUID
    locations: list = field(default_factory=lambda: [_Loc()])


@dataclass
class _Job:
    id: uuid.UUID
    company_id: uuid.UUID


class _FakeSession:
    """Returns the self Job on .get(); .execute() yields (job, version) rows."""

    def __init__(self, self_job: _Job, rows: list[tuple[_Job, _Version]]):
        self._self_job = self_job
        self._rows = rows

    def get(self, _model, _pk):
        return self._self_job

    def execute(self, _stmt):
        rows = self._rows

        class _Result:
            def all(self_inner):
                return rows

        return _Result()


def _make(title: str, candidate_titles: list[str]):
    company = uuid.uuid4()
    self_job = _Job(id=uuid.uuid4(), company_id=company)
    version = _Version(title=title, job_id=self_job.id)
    rows = []
    for t in candidate_titles:
        cj = _Job(id=uuid.uuid4(), company_id=company)
        cv = _Version(title=t, job_id=cj.id)
        rows.append((cj, cv))
    return version, _FakeSession(self_job, rows)


def test_above_threshold_matches() -> None:
    version, session = _make("Senior Software Engineer", ["Senior Software Enginer"])
    tier = FuzzyTitleTier(threshold=90, min_length=5)
    assert len(tier.find_candidates(version=version, session=session)) == 1


def test_below_threshold_no_match() -> None:
    version, session = _make("Senior Software Engineer", ["Junior Product Designer"])
    tier = FuzzyTitleTier(threshold=90, min_length=5)
    assert tier.find_candidates(version=version, session=session) == []


def test_short_self_title_skips_tier() -> None:
    version, session = _make("QA", ["QA"])  # normalized len 2 < min_length
    tier = FuzzyTitleTier(threshold=90, min_length=5)
    assert tier.find_candidates(version=version, session=session) == []


def test_short_candidate_title_skipped() -> None:
    version, session = _make("Quality Engineer", ["QA"])
    tier = FuzzyTitleTier(threshold=90, min_length=5)
    assert tier.find_candidates(version=version, session=session) == []
```

> Note: if the real `find_candidates` SQL statement cannot be constructed against the fakes, adjust the fakes minimally so `session.execute(...).all()` returns the rows — the assertions on gate/threshold behavior are what matter. The production query shape is unchanged from the current tier; only the per-row gate + scoring is new.

- [ ] **Step 2: Run to confirm failure**

Run: `pytest apps/api/tests/test_fuzzy_title_tier.py -q`
Expected: FAIL — `FuzzyTitleTier.__init__` does not yet accept `min_length`.

- [ ] **Step 3: Update imports in `matchers.py`**

Replace lines 24-25:

```python
from jobfitengine_deduplication.fuzzy_title import title_fuzzy_ratio
from jobfitengine_shared.fuzzy import DEFAULT_SIMILARITY_THRESHOLD
```

with:

```python
from jobfitengine_deduplication.fuzzy_title import normalize_title
from jobfitengine_shared.fuzzy import (
    DEFAULT_MIN_LENGTH,
    DEFAULT_SIMILARITY_THRESHOLD,
    similarity_score,
)
```

- [ ] **Step 4: Rewrite `FuzzyTitleTier`**

Replace the `FuzzyTitleTier` class (lines 124-167) with:

```python
class FuzzyTitleTier:
    """Tier 4: rapidfuzz title match inside a (company_id, country) block.

    Titles whose normalized form is shorter than ``min_length`` are not
    fuzzy-compared — the tier yields no candidates for them.
    """

    name: MatchReason = MatchReason.FUZZY_TITLE

    def __init__(
        self,
        *,
        threshold: int = DEFAULT_SIMILARITY_THRESHOLD,
        min_length: int = DEFAULT_MIN_LENGTH,
    ) -> None:
        self._threshold = threshold
        self._min_length = min_length

    def find_candidates(
        self, *, version: canonical.JobVersion, session: Session,
    ) -> list[canonical.Job]:
        self_job = session.get(canonical.Job, version.job_id)
        if self_job is None:
            return []
        country = _primary_country_for(version)
        if country is None:
            return []
        self_title = normalize_title(version.title)
        if len(self_title) < self._min_length:
            return []

        stmt = (
            select(canonical.Job, canonical.JobVersion)
            .join(canonical.JobVersion, canonical.JobVersion.job_id == canonical.Job.id)
            .join(
                canonical.JobLocation,
                canonical.JobLocation.job_version_id == canonical.JobVersion.id,
            )
            .where(
                canonical.Job.company_id == self_job.company_id,
                canonical.Job.id != self_job.id,
                canonical.JobVersion.is_current.is_(True),
                canonical.JobVersion.normalization_status == NormalizationStatus.COMPLETED,
                canonical.JobLocation.is_primary.is_(True),
                canonical.JobLocation.country_iso2 == country,
            )
        )
        results: list[canonical.Job] = []
        seen: set[uuid.UUID] = set()
        for job, candidate_version in session.execute(stmt).all():
            if job.id in seen:
                continue
            cand_title = normalize_title(candidate_version.title)
            if len(cand_title) < self._min_length:
                continue
            if similarity_score(self_title, cand_title) >= self._threshold:
                seen.add(job.id)
                results.append(job)
        return results
```

- [ ] **Step 5: Thread the knobs through `TieredMatcher.default`**

Replace the `default` classmethod (lines 183-190):

```python
    @classmethod
    def default(cls) -> "TieredMatcher":
        return cls((
            UrlMatcherTier(),
            StrictFingerprintTier(),
            LooseFingerprintTier(),
            FuzzyTitleTier(),
        ))
```

with:

```python
    @classmethod
    def default(
        cls,
        *,
        title_threshold: int = DEFAULT_SIMILARITY_THRESHOLD,
        min_length: int = DEFAULT_MIN_LENGTH,
    ) -> "TieredMatcher":
        return cls((
            UrlMatcherTier(),
            StrictFingerprintTier(),
            LooseFingerprintTier(),
            FuzzyTitleTier(threshold=title_threshold, min_length=min_length),
        ))
```

- [ ] **Step 6: Inject settings in `dedup_tasks.py`**

Add to the imports (after line 25, `from app.services.deduplication.service import DeduplicationService`):

```python
from app.core.config import settings
from app.services.deduplication.matchers import TieredMatcher
```

Replace line 71:

```python
            DeduplicationService(s).deduplicate_version(version_uid)
```

with:

```python
            matcher = TieredMatcher.default(
                title_threshold=settings.fuzzy_title_threshold,
                min_length=settings.fuzzy_min_length,
            )
            DeduplicationService(s, matcher=matcher).deduplicate_version(version_uid)
```

- [ ] **Step 7: Run the dedup tests**

Run: `pytest apps/api/tests/test_fuzzy_title_tier.py -q && pytest apps/api/tests -q -k dedup`
Expected: PASS. If an existing dedup test asserted the old hardcoded behavior, confirm it still holds (defaults are unchanged: 90 / 5).

- [ ] **Step 8: Commit**

```bash
git add apps/api/app/services/deduplication/matchers.py \
        apps/api/app/workers/dedup_tasks.py \
        apps/api/tests/test_fuzzy_title_tier.py
git commit -m "Fuzzy config (M10): title tier length gate + settings injection"
```

---

## Task 6: Docs and `.env-example`

**Files:**
- Modify: `.env-example:96-100`
- Modify: `config/portals-yml-reference.md` (incl. resolution-order lines 541-543)
- Modify: `docs/components/normalization/README.md` (incl. env-var note at line 14)
- Modify: `scripts/run_normalization_demo.py:82-83`

- [ ] **Step 1: Update `.env-example`**

Replace lines 96-100:

```
# Fuzzy enum-mapping defaults (rapidfuzz Levenshtein distance).
# ...
# enum_mappings.<field>.fuzzy and enum_mappings.<field>.mappings.<key>.fuzzy.
NORMALIZATION_FUZZY_MAX_L_DIST=1
NORMALIZATION_FUZZY_MIN_LENGTH=5
```

with:

```
# Fuzzy matching — global; applies to BOTH enum normalization (distance mode)
# and tier-4 title deduplication (similarity mode). No per-portal/per-field
# configuration exists; these three values apply across the board.
# Title similarity cutoff, 0-100 (>= matches):
FUZZY_TITLE_THRESHOLD=90
# Enum Levenshtein edit-distance budget (0 = exact-only):
FUZZY_ENUM_MAX_DIST=1
# Shared gate: inputs shorter than this are never fuzzy-matched:
FUZZY_MIN_LENGTH=5
```

- [ ] **Step 2: Update `config/portals-yml-reference.md`**

Find the section documenting the `fuzzy:` block (field-level and per-key `max_l_dist` / `min_length` / `enabled`) and replace it with a short note:

```markdown
> **Fuzzy matching is global, not per-field.** Enum mappings are matched by
> exact lookup first, then a Levenshtein-distance pass bounded by the global
> `FUZZY_ENUM_MAX_DIST`, gated by `FUZZY_MIN_LENGTH` (see `.env-example`).
> A `fuzzy:` key inside a `mapping:` block is no longer accepted and will fail
> config validation.
```

Remove any `mapping:` example that includes a `fuzzy:` sub-block (e.g. the `remote_policy` example), leaving the plain exact-mapping form. In particular, delete the resolution-order documentation around lines 541-543 (`key.fuzzy.max_l_dist ?? field.fuzzy.max_l_dist ?? NORMALIZATION_FUZZY_MAX_L_DIST` and the `NORMALIZATION_FUZZY_MAX_L_DIST=1`, `NORMALIZATION_FUZZY_MIN_LENGTH=5` defaults line) — that hierarchy no longer exists.

- [ ] **Step 3: Update `docs/components/normalization/README.md`**

Remove any description of field-level / per-key fuzzy knobs; state that fuzziness is configured globally via the three `FUZZY_*` env vars and document their meaning (mirror the `.env-example` comment). Update the env-var note at line 14 that currently reads `NORMALIZATION_FUZZY_MAX_L_DIST` / `NORMALIZATION_FUZZY_MIN_LENGTH` to the new names. Keep the rest of the README intact.

- [ ] **Step 4: Update the demo script env-var names**

In `scripts/run_normalization_demo.py`, replace lines 82-83:

```python
            max_l_dist=int(os.getenv("NORMALIZATION_FUZZY_MAX_L_DIST", "1")),
            min_length=int(os.getenv("NORMALIZATION_FUZZY_MIN_LENGTH", "5")),
```

with:

```python
            max_l_dist=int(os.getenv("FUZZY_ENUM_MAX_DIST", "1")),
            min_length=int(os.getenv("FUZZY_MIN_LENGTH", "5")),
```

- [ ] **Step 5: Commit**

```bash
git add .env-example config/portals-yml-reference.md \
        docs/components/normalization/README.md \
        scripts/run_normalization_demo.py
git commit -m "Fuzzy config (M10): docs, env-example, demo script for global FUZZY_* knobs"
```

---

## Task 7: Full suite + lint

- [ ] **Step 1: Run the whole test suite**

Run: `make test`
Expected: PASS. Investigate and fix any failure at its root cause (do not silence). Likely touch-points if something fails: a leftover importer of a deleted preset, a fixture still declaring `fuzzy:`, or a test asserting the old env-var names.

- [ ] **Step 2: Lint/format**

Run: `make lint`
Expected: clean. Fix any issues.

- [ ] **Step 3: Update the graph**

Run: `graphify update .`
Expected: AST-only refresh, no API cost.

- [ ] **Step 4: Final commit (only if Steps 1-3 changed files)**

```bash
git add -A
git commit -m "Fuzzy config (M10): suite green + graph refresh"
```

---

## Definition of Done

- Three env vars (`FUZZY_TITLE_THRESHOLD`, `FUZZY_ENUM_MAX_DIST`, `FUZZY_MIN_LENGTH`) are the only fuzzy configuration; defaults 90 / 1 / 5.
- No per-portal/per-field/per-key fuzzy config; a `fuzzy:` block fails validation.
- Both modes preserved: similarity for titles, distance for enums.
- Title tier skips entirely below `FUZZY_MIN_LENGTH`.
- `make test` and `make lint` pass; docs and `.env-example` updated.
