# Fuzzy Enum Matching Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the `enum_mapping` extractor's fuzzy matching configurable per-rule (per-field default + per-source-key override) with `.env`-backed global defaults, and unify the matching path used by the strategy and the pipeline's post-extraction canonicalization step.

**Architecture:** A new `EnumFuzzyMatcher` consumes a typed `EnumFieldMapping` (field-level `fuzzy:` defaults + a `mappings:` block where each entry can override `max_l_dist` / `enabled`). Per-rule knobs are resolved at config-load time onto immutable `_ResolvedRule` dataclasses; runtime match calls walk the pre-resolved list. The matcher runs case-insensitive exact lookup first, then a fuzzy pass gated by field-level `min_length` using `rapidfuzz.distance.Levenshtein.distance` with a `score_cutoff` short-circuit. Both the `EnumMappingExtractor` and `NormalizationPipeline._apply_enum_mapping` consume one matcher instance per enum-mapped field. Global defaults flow into the env-free package via `EnumFuzzyDefaults` passed to `NormalizationPipeline.__init__`; the API layer reads them from `Settings`.

**Tech Stack:** Python 3.12 · pytest · Pydantic v2 · pydantic_settings · rapidfuzz · pure-Python dataclasses.

**Spec:** [`docs/superpowers/specs/2026-05-18-fuzzy-enum-matching-design.md`](../specs/2026-05-18-fuzzy-enum-matching-design.md)

---

## File Map

**Create:**
- `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py` — `EnumFuzzyDefaults`, `MatchResult`, `_ResolvedRule`, `_bake_rules`, `EnumFuzzyMatcher`.
- `packages/normalization/tests/test_enum_fuzzy_matcher.py` — matcher unit tests (exact, fuzzy, gating, overrides, tie-break).

**Modify:**
- `packages/normalization/src/jobfitengine_normalization/config.py` — add `EnumFieldFuzzy`, `EnumKeyFuzzy`, `EnumKeyRule`, `EnumFieldMapping`; per-key shorthand normalizer; switch `FieldMappingConfig.enum_mappings` to `dict[str, EnumFieldMapping]`; emit clear error on legacy flat shorthand.
- `packages/normalization/tests/test_config.py` — schema validation tests.
- `packages/normalization/src/jobfitengine_normalization/extractors/enum_mapping.py` — slim down to a thin shim over `EnumFuzzyMatcher`; constructor takes the matcher.
- `packages/normalization/tests/test_extractor_enum_mapping.py` — rewrite against new constructor; cover distance-based provenance.
- `packages/normalization/src/jobfitengine_normalization/pipeline.py` — accept `enum_fuzzy_defaults` in `__init__`; build per-field matchers; route both extractor and post-step through them.
- `packages/normalization/tests/test_pipeline_smoke.py` — add post-extraction fuzzy canonicalization test.
- `packages/normalization/tests/fixtures/golden/golden_*.json` — re-baseline 7 portal goldens (source_path strings reflect distance-based provenance).
- `config/portals.example.yml` — migrate all 7 `enum_mappings:` blocks from flat shorthand to the `mappings:` schema.
- `apps/api/app/core/config.py` — add `normalization_fuzzy_max_l_dist` and `normalization_fuzzy_min_length` settings.
- `apps/api/app/workers/normalization_tasks.py` — construct `EnumFuzzyDefaults` from settings and pass to `NormalizationPipeline`.
- `scripts/run_normalization_demo.py` — same as above (reads env via local `Settings` or `os.getenv`).
- `.env-example` — document the two new vars.
- `docs/components/normalization/README.md` — add M2.2 status row + spec/plan links; document the `.env` knobs.

**Run after every commit:**

```bash
make test-normalization
```

---

## Task 1: `EnumFuzzyDefaults` value object

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`
- Test: `packages/normalization/tests/test_enum_fuzzy_matcher.py` *(new)*

- [ ] **Step 1: Write the failing test**

Create `packages/normalization/tests/test_enum_fuzzy_matcher.py`:

```python
from __future__ import annotations

from jobfitengine_normalization.extractors.enum_fuzzy import EnumFuzzyDefaults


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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest packages/normalization/tests/test_enum_fuzzy_matcher.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named '...enum_fuzzy'`

- [ ] **Step 3: Create the module**

Create `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`:

```python
"""Fuzzy enum matching engine.

Builds an immutable list of resolved per-key rules from a configured
EnumFieldMapping plus a global EnumFuzzyDefaults, then answers
match queries with case-insensitive exact lookup followed by a
length-gated fuzzy pass via rapidfuzz Levenshtein distance.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EnumFuzzyDefaults:
    """Global defaults for fuzzy enum matching. Pipeline-wide.

    The normalization package is env-free; the API layer
    (apps/api/app/core/config.py) reads NORMALIZATION_FUZZY_MAX_L_DIST
    and NORMALIZATION_FUZZY_MIN_LENGTH and constructs this value object
    when building the pipeline.
    """

    max_l_dist: int = 1
    min_length: int = 5
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest packages/normalization/tests/test_enum_fuzzy_matcher.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py \
        packages/normalization/tests/test_enum_fuzzy_matcher.py
git commit -m "Normalization (M2.2): add EnumFuzzyDefaults value object."
```

---

## Task 2: Pydantic config models (`EnumFieldFuzzy`, `EnumKeyFuzzy`, `EnumKeyRule`, `EnumFieldMapping`)

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/config.py`
- Test: `packages/normalization/tests/test_config.py`

- [ ] **Step 1: Write the failing tests**

Append to `packages/normalization/tests/test_config.py`:

```python
import pytest
from pydantic import ValidationError

from jobfitengine_normalization.config import (
    EnumFieldFuzzy,
    EnumFieldMapping,
    EnumKeyFuzzy,
    EnumKeyRule,
)


def test_enum_field_fuzzy_defaults_are_none_meaning_inherit() -> None:
    f = EnumFieldFuzzy()
    assert f.max_l_dist is None
    assert f.min_length is None
    assert f.enabled is True


def test_enum_field_fuzzy_rejects_negative_max_l_dist() -> None:
    with pytest.raises(ValidationError, match="must be >= 0"):
        EnumFieldFuzzy(max_l_dist=-1)


def test_enum_field_fuzzy_rejects_negative_min_length() -> None:
    with pytest.raises(ValidationError, match="must be >= 0"):
        EnumFieldFuzzy(min_length=-1)


def test_enum_key_fuzzy_rejects_min_length_via_extra_forbid() -> None:
    with pytest.raises(ValidationError, match="(?i)extra"):
        EnumKeyFuzzy.model_validate({"max_l_dist": 1, "min_length": 5})


def test_enum_key_fuzzy_accepts_max_l_dist_and_enabled() -> None:
    k = EnumKeyFuzzy(max_l_dist=2, enabled=False)
    assert k.max_l_dist == 2
    assert k.enabled is False


def test_enum_key_rule_requires_canonical() -> None:
    with pytest.raises(ValidationError, match="canonical"):
        EnumKeyRule.model_validate({})


def test_enum_key_rule_accepts_fuzzy_override() -> None:
    r = EnumKeyRule(canonical="full_time", fuzzy=EnumKeyFuzzy(max_l_dist=3))
    assert r.canonical == "full_time"
    assert r.fuzzy is not None
    assert r.fuzzy.max_l_dist == 3


def test_enum_field_mapping_requires_mappings_key() -> None:
    with pytest.raises(ValidationError, match="mappings"):
        EnumFieldMapping.model_validate({"fuzzy": {"max_l_dist": 1}})


def test_enum_field_mapping_rejects_empty_mappings() -> None:
    with pytest.raises(ValidationError, match="at least one"):
        EnumFieldMapping.model_validate({"mappings": {}})


def test_enum_field_mapping_accepts_minimal_form() -> None:
    m = EnumFieldMapping.model_validate({
        "mappings": {"Full-time": {"canonical": "full_time"}},
    })
    assert m.fuzzy is None
    assert m.mappings["Full-time"].canonical == "full_time"


def test_enum_field_mapping_rejects_unknown_fuzzy_key() -> None:
    with pytest.raises(ValidationError, match="(?i)extra"):
        EnumFieldMapping.model_validate({
            "fuzzy": {"bogus": 1},
            "mappings": {"X": {"canonical": "y"}},
        })
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest packages/normalization/tests/test_config.py -v -k "fuzzy or field_mapping or key_rule"`
Expected: All FAIL with `ImportError: cannot import name 'EnumFieldFuzzy' ...`

- [ ] **Step 3: Add the four Pydantic models**

Edit `packages/normalization/src/jobfitengine_normalization/config.py`. Add the new imports and models *above* the existing `FieldMappingConfig` class:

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
    """Per-key override. min_length is intentionally not accepted here:
    the gate is field-level only. Use ``enabled: false`` to suppress
    fuzz on a single short key.
    """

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

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest packages/normalization/tests/test_config.py -v -k "fuzzy or field_mapping or key_rule"`
Expected: All PASS (10 passed)

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/config.py \
        packages/normalization/tests/test_config.py
git commit -m "Normalization (M2.2): Pydantic models for per-rule fuzzy enum config."
```

---

## Task 3: Per-key shorthand pre-pass

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/config.py`
- Test: `packages/normalization/tests/test_config.py`

The pre-pass lets authors write `Full-time: full_time` instead of `Full-time: {canonical: full_time}` inside `mappings:`. It rejects the old flat shorthand at the field level (where `mappings:`/`fuzzy:` would otherwise live).

- [ ] **Step 1: Write the failing tests**

Append to `packages/normalization/tests/test_config.py`:

```python
def test_per_key_shorthand_normalizes_to_canonical_dict() -> None:
    """`Full-time: full_time` and `Full-time: {canonical: full_time}` are equivalent."""
    short = EnumFieldMapping.model_validate({
        "mappings": {"Full-time": "full_time"},
    })
    expanded = EnumFieldMapping.model_validate({
        "mappings": {"Full-time": {"canonical": "full_time"}},
    })
    assert short.mappings["Full-time"].canonical == "full_time"
    assert short.model_dump() == expanded.model_dump()


def test_per_key_shorthand_can_mix_with_expanded() -> None:
    m = EnumFieldMapping.model_validate({
        "mappings": {
            "Full-time": "full_time",                                      # shorthand
            "Internship": {"canonical": "internship",                      # expanded
                            "fuzzy": {"max_l_dist": 2}},
        },
    })
    assert m.mappings["Full-time"].canonical == "full_time"
    assert m.mappings["Full-time"].fuzzy is None
    assert m.mappings["Internship"].fuzzy is not None
    assert m.mappings["Internship"].fuzzy.max_l_dist == 2


def test_legacy_flat_shorthand_at_field_level_is_rejected() -> None:
    """The old `enum_mappings.<field>: {src: canonical}` shape no longer parses."""
    with pytest.raises(ValidationError):
        EnumFieldMapping.model_validate({
            "Full-time": "full_time",
            "Part-time": "part_time",
        })


def test_field_mapping_config_top_level_rejects_flat_shorthand() -> None:
    """FieldMappingConfig.enum_mappings expects EnumFieldMapping values, not flat dicts."""
    with pytest.raises(ValidationError):
        FieldMappingConfig.model_validate({
            "enum_mappings": {
                "employment_type": {"Full-time": "full_time"},
            },
        })
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest packages/normalization/tests/test_config.py -v -k "shorthand or flat_shorthand"`
Expected: FAIL — `Input should be a valid dictionary` or similar for the shorthand value.

- [ ] **Step 3: Add the pre-pass validator**

Edit `EnumFieldMapping` in `packages/normalization/src/jobfitengine_normalization/config.py` — add a `mode="before"` field validator that wraps bare strings into `{canonical: ...}`:

```python
class EnumFieldMapping(BaseModel):
    """All mappings + field-level fuzzy defaults for one enum-mapped field."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fuzzy: EnumFieldFuzzy | None = None
    mappings: dict[str, EnumKeyRule]

    @field_validator("mappings", mode="before")
    @classmethod
    def _normalize_shorthand(cls, v: Any) -> Any:
        """Rewrite `Key: canonical_string` to `Key: {canonical: canonical_string}`.

        Leaves dict-valued entries untouched. Non-dict / non-str entry
        values pass through and are flagged downstream by EnumKeyRule.
        """
        if not isinstance(v, dict):
            return v
        return {
            k: ({"canonical": entry} if isinstance(entry, str) else entry)
            for k, entry in v.items()
        }

    @field_validator("mappings")
    @classmethod
    def _non_empty(cls, v: dict[str, EnumKeyRule]) -> dict[str, EnumKeyRule]:
        if not v:
            raise ValueError("mappings must declare at least one entry")
        return v
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest packages/normalization/tests/test_config.py -v -k "shorthand or flat_shorthand"`
Expected: All PASS (4 passed).

Also run the full config suite to ensure no regression:

```bash
pytest packages/normalization/tests/test_config.py -v
```

Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/config.py \
        packages/normalization/tests/test_config.py
git commit -m "Normalization (M2.2): per-key shorthand pre-pass for enum mappings."
```

---

## Task 4: `EnumFuzzyMatcher` — exact-only path

The matcher's exact pass is dead simple: lowercased lookup with no length gate. Building it now in isolation, before the fuzzy branch lands.

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`
- Modify: `packages/normalization/tests/test_enum_fuzzy_matcher.py`

- [ ] **Step 1: Write the failing tests**

Append to `packages/normalization/tests/test_enum_fuzzy_matcher.py`:

```python
from jobfitengine_normalization.config import EnumFieldMapping
from jobfitengine_normalization.extractors.enum_fuzzy import (
    EnumFuzzyMatcher,
    MatchResult,
)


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest packages/normalization/tests/test_enum_fuzzy_matcher.py -v`
Expected: All FAIL with `ImportError: cannot import name 'EnumFuzzyMatcher'`.

- [ ] **Step 3: Implement exact-only matcher**

Edit `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`. Replace the file contents with:

```python
"""Fuzzy enum matching engine.

Builds an immutable list of resolved per-key rules from a configured
EnumFieldMapping plus a global EnumFuzzyDefaults, then answers
match queries with case-insensitive exact lookup followed by a
length-gated fuzzy pass via rapidfuzz Levenshtein distance.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..config import EnumFieldMapping


@dataclass(frozen=True, slots=True)
class EnumFuzzyDefaults:
    """Global defaults for fuzzy enum matching. Pipeline-wide."""

    max_l_dist: int = 1
    min_length: int = 5


@dataclass(frozen=True, slots=True)
class _ResolvedRule:
    source_lower: str
    source_original: str
    canonical: str
    max_l_dist: int
    fuzzy_enabled: bool


@dataclass(frozen=True, slots=True)
class MatchResult:
    canonical: str
    source_key: str
    mode: Literal["exact", "fuzzy"]
    distance: int


def _resolve_rules(
    field: EnumFieldMapping, defaults: EnumFuzzyDefaults,
) -> list[_ResolvedRule]:
    """Bake field-default + per-key override + global default into one tuple per rule."""
    field_max_l_dist = (
        field.fuzzy.max_l_dist if (field.fuzzy and field.fuzzy.max_l_dist is not None)
        else defaults.max_l_dist
    )
    field_enabled = field.fuzzy.enabled if field.fuzzy else True

    rules: list[_ResolvedRule] = []
    for source, rule in field.mappings.items():
        key_max_l_dist = (
            rule.fuzzy.max_l_dist if (rule.fuzzy and rule.fuzzy.max_l_dist is not None)
            else field_max_l_dist
        )
        key_enabled = rule.fuzzy.enabled if rule.fuzzy else True
        rules.append(_ResolvedRule(
            source_lower=source.strip().lower(),
            source_original=source,
            canonical=rule.canonical,
            max_l_dist=key_max_l_dist,
            fuzzy_enabled=field_enabled and key_enabled,
        ))
    return rules


def _resolve_min_length(
    field: EnumFieldMapping, defaults: EnumFuzzyDefaults,
) -> int:
    if field.fuzzy and field.fuzzy.min_length is not None:
        return field.fuzzy.min_length
    return defaults.min_length


class EnumFuzzyMatcher:
    """Resolve a raw string to a canonical enum value, exact first then fuzzy."""

    __slots__ = ("_rules", "_exact", "_gate_min_length")

    def __init__(self, field: EnumFieldMapping, defaults: EnumFuzzyDefaults) -> None:
        self._rules: list[_ResolvedRule] = _resolve_rules(field, defaults)
        self._exact: dict[str, _ResolvedRule] = {
            rule.source_lower: rule for rule in self._rules
        }
        self._gate_min_length: int = _resolve_min_length(field, defaults)

    def match(self, raw: str) -> MatchResult | None:
        candidate = raw.strip().lower()
        if not candidate:
            return None
        hit = self._exact.get(candidate)
        if hit is not None:
            return MatchResult(
                canonical=hit.canonical,
                source_key=hit.source_original,
                mode="exact",
                distance=0,
            )
        return None  # fuzzy path lands in Task 5
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest packages/normalization/tests/test_enum_fuzzy_matcher.py -v`
Expected: All PASS (8 passed counting Task 1's two).

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py \
        packages/normalization/tests/test_enum_fuzzy_matcher.py
git commit -m "Normalization (M2.2): EnumFuzzyMatcher with exact-only path."
```

---

## Task 5: `EnumFuzzyMatcher` — fuzzy path with `min_length` gate and override resolution

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`
- Modify: `packages/normalization/tests/test_enum_fuzzy_matcher.py`

- [ ] **Step 1: Write the failing tests**

Append to `packages/normalization/tests/test_enum_fuzzy_matcher.py`:

```python
def _mapping_with_fuzzy(fuzzy: dict | None, **entries) -> EnumFieldMapping:
    """Build an EnumFieldMapping with a field-level fuzzy block and mixed-shape entries."""
    blob: dict = {"mappings": entries}
    if fuzzy is not None:
        blob["fuzzy"] = fuzzy
    return EnumFieldMapping.model_validate(blob)


def test_fuzzy_match_within_max_l_dist() -> None:
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 1, "min_length": 5}, **{"Full-time": "full_time"}),
        EnumFuzzyDefaults(),
    )
    result = matcher.match("Full-tyme")  # one substitution
    assert result is not None
    assert result.mode == "fuzzy"
    assert result.distance == 1
    assert result.canonical == "full_time"


def test_fuzzy_miss_beyond_max_l_dist() -> None:
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 1, "min_length": 5}, **{"Full-time": "full_time"}),
        EnumFuzzyDefaults(),
    )
    assert matcher.match("Fll-tymee") is None  # distance 2


def test_min_length_blocks_fuzzy_for_short_input() -> None:
    """Input shorter than min_length must NOT fuzz-match. Exact lookups are unaffected."""
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 1, "min_length": 5}, **{"part_time": "part_time"}),
        EnumFuzzyDefaults(),
    )
    assert matcher.match("part") is None       # len 4 < 5, fuzzy gate active
    assert matcher.match("part_time") is not None  # exact still works


def test_min_length_uses_global_default_when_field_omits_it() -> None:
    """defaults.min_length kicks in if field doesn't override."""
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 1}, **{"abcdefghi": "x"}),
        EnumFuzzyDefaults(max_l_dist=1, min_length=7),
    )
    assert matcher.match("abcdef") is None       # len 6 < 7, gated
    assert matcher.match("abcdefXhi") is not None  # len 9, distance 1, allowed


def test_field_default_max_l_dist_used_when_global_smaller() -> None:
    """Field-level fuzzy.max_l_dist beats the global default."""
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 3, "min_length": 4}, **{"Full-time": "full_time"}),
        EnumFuzzyDefaults(max_l_dist=1, min_length=5),
    )
    assert matcher.match("Fll-tymee") is not None  # distance 2, allowed by field's 3


def test_per_key_override_loosens_max_l_dist() -> None:
    field = EnumFieldMapping.model_validate({
        "fuzzy": {"max_l_dist": 1, "min_length": 4},
        "mappings": {
            "Full-time":  {"canonical": "full_time"},
            "Internship": {"canonical": "internship", "fuzzy": {"max_l_dist": 3}},
        },
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults())
    # 'Internshyp' (1) is allowed everywhere; 'Internshyyy' (3) needs the override.
    assert matcher.match("Internshyyy") is not None


def test_per_key_override_disables_fuzz_for_one_key() -> None:
    field = EnumFieldMapping.model_validate({
        "fuzzy": {"max_l_dist": 2, "min_length": 2},
        "mappings": {
            "Full-time": {"canonical": "full_time"},
            "PT":        {"canonical": "part_time", "fuzzy": {"enabled": False}},
        },
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults())
    assert matcher.match("PT") is not None            # exact still works
    assert matcher.match("PX") is None                # fuzz disabled for PT key
    assert matcher.match("Full-tyme") is not None     # other key still fuzz-matches


def test_field_disables_fuzz_for_all_keys() -> None:
    field = EnumFieldMapping.model_validate({
        "fuzzy": {"enabled": False},
        "mappings": {"Full-time": {"canonical": "full_time"}},
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults())
    assert matcher.match("Full-time") is not None    # exact survives
    assert matcher.match("Full-tyme") is None        # fuzz disabled


def test_tie_break_prefers_first_declared_rule() -> None:
    field = EnumFieldMapping.model_validate({
        "fuzzy": {"max_l_dist": 2, "min_length": 4},
        "mappings": {
            "abcde": {"canonical": "first"},
            "abxde": {"canonical": "second"},
        },
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults())
    result = matcher.match("abqde")  # distance 1 from both
    assert result is not None
    assert result.canonical == "first"


def test_lower_distance_wins_over_first_declared() -> None:
    """Tie-break only kicks in when distances are equal. Closer wins outright."""
    field = EnumFieldMapping.model_validate({
        "fuzzy": {"max_l_dist": 3, "min_length": 4},
        "mappings": {
            "alpha":  {"canonical": "first"},   # distance 2 from "alphaxy"
            "alphax": {"canonical": "second"},  # distance 1 from "alphaxy"
        },
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults())
    result = matcher.match("alphaxy")
    assert result is not None
    assert result.canonical == "second"
    assert result.distance == 1


def test_max_l_dist_zero_is_exact_only() -> None:
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 0, "min_length": 4}, **{"Full-time": "full_time"}),
        EnumFuzzyDefaults(),
    )
    assert matcher.match("Full-time") is not None
    assert matcher.match("Full-tyme") is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest packages/normalization/tests/test_enum_fuzzy_matcher.py -v -k fuzzy or override or tie_break or min_length or max_l_dist_zero`
Expected: All FAIL — the matcher currently returns None after the exact pass.

- [ ] **Step 3: Implement the fuzzy branch**

Edit `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`. Replace the `match` method body to add the fuzzy branch. Final method:

```python
    def match(self, raw: str) -> MatchResult | None:
        candidate = raw.strip().lower()
        if not candidate:
            return None
        hit = self._exact.get(candidate)
        if hit is not None:
            return MatchResult(
                canonical=hit.canonical,
                source_key=hit.source_original,
                mode="exact",
                distance=0,
            )
        if len(candidate) < self._gate_min_length:
            return None
        best = self._best_fuzzy(candidate)
        if best is None:
            return None
        distance, rule = best
        return MatchResult(
            canonical=rule.canonical,
            source_key=rule.source_original,
            mode="fuzzy",
            distance=distance,
        )

    def _best_fuzzy(self, candidate: str) -> tuple[int, _ResolvedRule] | None:
        """Walk enabled rules; return (distance, rule) with the minimum distance.

        Ties resolve to the first-declared rule via the stable iteration
        order of self._rules.
        """
        from rapidfuzz.distance import Levenshtein

        best: tuple[int, _ResolvedRule] | None = None
        for rule in self._rules:
            if not rule.fuzzy_enabled:
                continue
            distance = Levenshtein.distance(
                candidate, rule.source_lower, score_cutoff=rule.max_l_dist + 1,
            )
            if distance > rule.max_l_dist:
                continue
            if best is None or distance < best[0]:
                best = (distance, rule)
        return best
```

The `from rapidfuzz.distance import Levenshtein` is inside `_best_fuzzy` to keep import cost off the cold path when fuzz isn't reached, but feel free to hoist it to module-level if your linter complains — both are correct.

- [ ] **Step 4: Run all matcher tests**

Run: `pytest packages/normalization/tests/test_enum_fuzzy_matcher.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py \
        packages/normalization/tests/test_enum_fuzzy_matcher.py
git commit -m "Normalization (M2.2): fuzzy path + override resolution in EnumFuzzyMatcher."
```

---

## Task 6: Atomic integration — config loader, extractor, pipeline, portals.yml

The matcher is ready and tested in isolation. This task plugs it into the production paths. Because the loader type changes (`FieldMappingConfig.enum_mappings: dict[str, EnumFieldMapping]`), the pipeline construction changes, and the seven portal YAML blocks all need to migrate in lockstep, this lands as **one commit** — the codebase is in a broken state between any sub-steps below until the final test run is green.

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/config.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/enum_mapping.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/pipeline.py`
- Modify: `packages/normalization/tests/test_extractor_enum_mapping.py`
- Modify: `config/portals.example.yml`

- [ ] **Step 1: Switch `FieldMappingConfig.enum_mappings` to the new model**

Edit `packages/normalization/src/jobfitengine_normalization/config.py`. Update the `FieldMappingConfig` class:

```python
class FieldMappingConfig(BaseModel):
    """Per-portal normalization rules."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fields: dict[str, list[FieldStrategy]] = Field(default_factory=dict)
    enum_mappings: dict[str, EnumFieldMapping] = Field(default_factory=dict)
    llm: LLMNormalizationConfig | None = None
```

- [ ] **Step 2: Slim down `EnumMappingExtractor`**

Replace `packages/normalization/src/jobfitengine_normalization/extractors/enum_mapping.py` contents:

```python
"""Enum-mapping extractor: thin shim over EnumFuzzyMatcher.

Mappings come from the per-portal config (``enum_mappings.<field>``).
The pipeline builds one EnumFuzzyMatcher per field and hands it to one
EnumMappingExtractor instance.
"""

from __future__ import annotations

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext, _resolve_path
from .enum_fuzzy import EnumFuzzyMatcher


class EnumMappingExtractor:
    name = "enum_mapping"

    def __init__(self, matcher: EnumFuzzyMatcher) -> None:
        self._matcher = matcher

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(
                found=False, strategy=self.name,
                error="enum_mapping strategy requires 'path'",
            )
        raw = _resolve_path(spec.path, ctx)
        if raw is None:
            return ExtractionResult(
                found=False, strategy=self.name, source_path=spec.path,
            )
        if not isinstance(raw, str):
            return ExtractionResult(
                found=False, strategy=self.name, source_path=spec.path,
                error=(
                    f"enum_mapping expects str at {spec.path!r}, "
                    f"got {type(raw).__name__}"
                ),
            )
        match = self._matcher.match(raw)
        if match is None:
            return ExtractionResult(
                found=False, strategy=self.name,
                source_path=f"enum_mapping:{spec.path}",
            )
        suffix = "exact" if match.mode == "exact" else f"fuzzy:dist={match.distance}"
        return ExtractionResult(
            found=True,
            raw_value=match.canonical,
            strategy=self.name,
            source_path=f"enum_mapping[{suffix}]:{spec.path}",
        )
```

- [ ] **Step 3: Rewrite the extractor unit tests**

Replace `packages/normalization/tests/test_extractor_enum_mapping.py` contents:

```python
from __future__ import annotations

from jobfitengine_normalization.config import EnumFieldMapping, FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.enum_fuzzy import (
    EnumFuzzyDefaults,
    EnumFuzzyMatcher,
)
from jobfitengine_normalization.extractors.enum_mapping import EnumMappingExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def _build_extractor(
    mappings: dict[str, str],
    *,
    fuzzy: dict | None = None,
    defaults: EnumFuzzyDefaults | None = None,
) -> EnumMappingExtractor:
    blob: dict = {"mappings": mappings}
    if fuzzy is not None:
        blob["fuzzy"] = fuzzy
    field = EnumFieldMapping.model_validate(blob)
    matcher = EnumFuzzyMatcher(field, defaults or EnumFuzzyDefaults())
    return EnumMappingExtractor(matcher)


_REMOTE_MAPPINGS = {
    "TELECOMMUTE": "remote",
    "REMOTE":      "remote",
    "hybrid work": "hybrid",
    "home office": "hybrid",
    "onsite":      "onsite",
}


def test_exact_match() -> None:
    ext = _build_extractor(_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.job_location_type"),
        _ctx({"job_location_type": "TELECOMMUTE"}),
    )
    assert res.found and res.raw_value == "remote"
    assert res.source_path == "enum_mapping[exact]:raw.job_location_type"


def test_case_insensitive_match() -> None:
    ext = _build_extractor(_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "telecommute"}),
    )
    assert res.found and res.raw_value == "remote"


def test_fuzzy_match_when_enabled_at_field_level() -> None:
    ext = _build_extractor(
        _REMOTE_MAPPINGS, fuzzy={"max_l_dist": 1, "min_length": 5},
    )
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "hybrid-work"}),
    )
    assert res.found and res.raw_value == "hybrid"
    assert res.source_path == "enum_mapping[fuzzy:dist=1]:raw.kind"


def test_no_match_returns_not_found_with_enum_mapping_prefix() -> None:
    ext = _build_extractor(
        _REMOTE_MAPPINGS, fuzzy={"max_l_dist": 0, "min_length": 5},
    )
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "potato"}),
    )
    assert not res.found and res.raw_value is None
    assert res.source_path == "enum_mapping:raw.kind"


def test_missing_path_argument_is_error() -> None:
    ext = _build_extractor(_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path=None),
        _ctx({"job_location_type": "TELECOMMUTE"}),
    )
    assert not res.found
    assert res.error == "enum_mapping strategy requires 'path'"


def test_non_string_input_is_error() -> None:
    ext = _build_extractor(_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": 42}),
    )
    assert not res.found
    assert res.error is not None
    assert "expects str" in res.error
```

- [ ] **Step 4: Wire `EnumFuzzyDefaults` and matchers into `NormalizationPipeline`**

Edit `packages/normalization/src/jobfitengine_normalization/pipeline.py`. Apply these three changes:

**(a) Imports** — at the top of the file, alongside the existing extractor imports:

```python
from .extractors.enum_fuzzy import EnumFuzzyDefaults, EnumFuzzyMatcher
```

**(b) Constructor** — replace the existing `__init__`:

```python
    def __init__(
        self, *,
        normalizer_version: str,
        enum_fuzzy_defaults: EnumFuzzyDefaults | None = None,
    ) -> None:
        self._version = normalizer_version
        self._enum_defaults = enum_fuzzy_defaults or EnumFuzzyDefaults()
        self._strategies: dict[str, ExtractorStrategy] = {
            "jsonpath": JsonPathExtractor(),
            "regex": RegexExtractor(),
            "html_to_markdown": HtmlToMarkdownExtractor(),
            "html_to_text": HtmlToTextExtractor(),
            "css_selector": CssSelectorExtractor(),
            "literal": LiteralExtractor(),
            "heuristic": HeuristicExtractor(),
            "llm": LLMExtractor(),
        }
```

**(c) `run()` body** — replace the matcher/extractor construction and the call site for `_apply_enum_mapping`. The starting block currently reads:

```python
        enum_mapping_per_field: dict[str, EnumMappingExtractor] = {
            field: EnumMappingExtractor(mappings=mapping)
            for field, mapping in config.enum_mappings.items()
        }

        for field, strategies in config.fields.items():
            result, attempts = self._try_strategies(
                field, strategies, ctx, enum_mapping_per_field,
            )
            if (result.found
                    and field in config.enum_mappings
                    and not result.strategy.startswith("enum_mapping")):
                result = self._apply_enum_mapping(
                    result, mapping=config.enum_mappings[field],
                )
```

Replace it with:

```python
        matchers: dict[str, EnumFuzzyMatcher] = {
            field: EnumFuzzyMatcher(mapping, self._enum_defaults)
            for field, mapping in config.enum_mappings.items()
        }
        enum_mapping_per_field: dict[str, EnumMappingExtractor] = {
            field: EnumMappingExtractor(matcher)
            for field, matcher in matchers.items()
        }

        for field, strategies in config.fields.items():
            result, attempts = self._try_strategies(
                field, strategies, ctx, enum_mapping_per_field,
            )
            if (result.found
                    and field in matchers
                    and not result.strategy.startswith("enum_mapping")):
                result = self._apply_enum_mapping(result, matcher=matchers[field])
```

**(d) `_apply_enum_mapping`** — replace the entire static method:

```python
    @staticmethod
    def _apply_enum_mapping(
        result: ExtractionResult, *, matcher: EnumFuzzyMatcher,
    ) -> ExtractionResult:
        """Post-process: canonicalize a string-typed extraction via the field's matcher.

        Same engine the enum_mapping strategy uses — so a regex / jsonpath
        result feeding an enum-typed field gets fuzzy matching too (per
        the 2026-05-18 spec §6.2 unification).
        """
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

- [ ] **Step 5: Migrate the seven `enum_mappings` blocks in `config/portals.example.yml`**

Each block is rewritten by adding a `mappings:` key under the field name. **No field-level `fuzzy:` blocks are added** — every field inherits the global defaults from `.env`. Exact diffs:

**Lever (around line 72):**

Before:
```yaml
      enum_mappings:
        employment_type:
          Full-time: full_time
          Part-time: part_time
          Contract:  contract
          Intern:    internship
          Internship: internship
```

After:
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

**Ashby (around line 148):**

Before:
```yaml
      enum_mappings:
        employment_type:
          FullTime:    full_time
          PartTime:    part_time
          Contract:    contract
          Intern:      internship
          Temporary:   temporary
```

After:
```yaml
      enum_mappings:
        employment_type:
          mappings:
            FullTime:    full_time
            PartTime:    part_time
            Contract:    contract
            Intern:      internship
            Temporary:   temporary
```

**Real Work From Anywhere (around line 220):**

Before:
```yaml
      enum_mappings:
        employment_type:
          FULL_TIME: full_time
          PART_TIME: part_time
          CONTRACTOR: contract
          INTERN: internship
        remote_policy:
          TELECOMMUTE: remote
          REMOTE: remote
          HYBRID: hybrid
```

After:
```yaml
      enum_mappings:
        employment_type:
          mappings:
            FULL_TIME: full_time
            PART_TIME: part_time
            CONTRACTOR: contract
            INTERN: internship
        remote_policy:
          mappings:
            TELECOMMUTE: remote
            REMOTE: remote
            HYBRID: hybrid
```

**Workew (around line 315):**

Before:
```yaml
      enum_mappings:
        employment_type:
          Full Time: full_time
          Part Time: part_time
          Contract:  contract
          Intern:    internship
          Freelance: freelance
```

After:
```yaml
      enum_mappings:
        employment_type:
          mappings:
            Full Time: full_time
            Part Time: part_time
            Contract:  contract
            Intern:    internship
            Freelance: freelance
```

**Actiris (around line 425):**

Before:
```yaml
      enum_mappings:
        employment_type:
          Temps plein:   full_time
          Temps partiel: part_time
        contract_term:
          Durée indéterminée: permanent
          Durée déterminée:   fixed_term
          Apprentissage:      apprenticeship
          Saisonnier:         seasonal
```

After:
```yaml
      enum_mappings:
        employment_type:
          mappings:
            Temps plein:   full_time
            Temps partiel: part_time
        contract_term:
          mappings:
            Durée indéterminée: permanent
            Durée déterminée:   fixed_term
            Apprentissage:      apprenticeship
            Saisonnier:         seasonal
```

**WeWorkRemotely (around line 516):**

Before:
```yaml
      enum_mappings:
        employment_type:
          Full-Time: full_time
          Part-Time: part_time
          Contract:  contract
          Internship: internship
          Freelance: freelance
```

After:
```yaml
      enum_mappings:
        employment_type:
          mappings:
            Full-Time: full_time
            Part-Time: part_time
            Contract:  contract
            Internship: internship
            Freelance: freelance
```

**Remotive (around line 601):**

Before:
```yaml
      enum_mappings:
        employment_type:
          full_time: full_time
          part_time: part_time
          contract:  contract
          internship: internship
          freelance:  freelance
```

After:
```yaml
      enum_mappings:
        employment_type:
          mappings:
            full_time: full_time
            part_time: part_time
            contract:  contract
            internship: internship
            freelance:  freelance
```

- [ ] **Step 6: Run the suite (everything except the golden regression)**

Run:

```bash
pytest packages/normalization/tests/ -v --ignore=packages/normalization/tests/test_pipeline_per_portal_golden.py
```

Expected: All PASS.

The golden regression is skipped here on purpose — its assertions encode the *old* source_path provenance strings and will be re-baselined in Task 7.

- [ ] **Step 7: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/config.py \
        packages/normalization/src/jobfitengine_normalization/extractors/enum_mapping.py \
        packages/normalization/src/jobfitengine_normalization/pipeline.py \
        packages/normalization/tests/test_extractor_enum_mapping.py \
        config/portals.example.yml
git commit -m "Normalization (M2.2): wire EnumFuzzyMatcher through pipeline + portals."
```

---

## Task 7: Re-baseline the seven portal goldens

The provenance `source_path` strings in `extraction_metadata` change from rapidfuzz-ratio form (e.g. `enum_mapping[exact]:raw.commitment`) to the same `[exact]` form plus, where fuzz fires, the new `[fuzzy:dist=N]` form. Today most demo fixtures hit the exact path, so the diff should be small — but the regeneration script is the safe path either way.

**Files:**
- Modify: `packages/normalization/tests/fixtures/golden/golden_lever-palantir.json`
- Modify: `packages/normalization/tests/fixtures/golden/golden_ashby-demo.json`
- Modify: `packages/normalization/tests/fixtures/golden/golden_realworkfromanywhere.json`
- Modify: `packages/normalization/tests/fixtures/golden/golden_workew.json`
- Modify: `packages/normalization/tests/fixtures/golden/golden_remotive.json`
- Modify: `packages/normalization/tests/fixtures/golden/golden_weworkremotely.json`
- Modify: `packages/normalization/tests/fixtures/golden/golden_actiris-brussels.json`

- [ ] **Step 1: Confirm the golden test currently fails**

Run:

```bash
pytest packages/normalization/tests/test_pipeline_per_portal_golden.py -v
```

Expected: FAILures on portals whose `extraction_metadata` carries an `enum_mapping` provenance string (or, if Task 6 already changed nothing observable for the demo inputs, this may pass — in which case skip Step 2 and commit nothing). Inspect the diff messages to confirm only `extraction_metadata.<field>.source_path` strings differ.

- [ ] **Step 2: Regenerate goldens**

Run the existing regeneration entry point baked into the test module:

```bash
python packages/normalization/tests/test_pipeline_per_portal_golden.py --regenerate
```

Expected: writes seven JSON files under `packages/normalization/tests/fixtures/golden/`.

- [ ] **Step 3: Eyeball the diff**

Run:

```bash
git diff --stat packages/normalization/tests/fixtures/golden/
git diff packages/normalization/tests/fixtures/golden/ | head -200
```

Expected: only `source_path` string changes inside `extraction_metadata`. **If you see canonical-value differences (e.g. `"raw_value"` flipping), STOP** — that's a behavior regression, not a provenance update. Investigate before committing.

- [ ] **Step 4: Run the golden test green**

Run:

```bash
pytest packages/normalization/tests/test_pipeline_per_portal_golden.py -v
```

Expected: 7 PASS.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/tests/fixtures/golden/
git commit -m "Normalization (M2.2): re-baseline portal goldens (distance-based provenance)."
```

---

## Task 8: Post-extraction fuzzy unification test

Adds an explicit regression test for the spec's §6.2 promise: when one strategy (e.g. `regex`) extracts a string that another field has `enum_mappings` for, the post-extraction canonicalization now uses the same fuzzy matcher.

**Files:**
- Create: `packages/normalization/tests/test_pipeline_post_extraction_canonicalization.py`

- [ ] **Step 1: Write the failing test**

Create `packages/normalization/tests/test_pipeline_post_extraction_canonicalization.py`:

```python
"""Regression: post-extraction enum canonicalization is fuzzy (spec M2.2 §6.2).

A non-enum_mapping strategy (here: regex) extracts a string that maps to
an enum-canonical value. The pipeline's _apply_enum_mapping post-step
must run that string through the same EnumFuzzyMatcher the enum_mapping
extractor would have used.
"""

from __future__ import annotations

from jobfitengine_normalization import NormalizationPipeline
from jobfitengine_normalization.config import FieldMappingConfig
from jobfitengine_normalization.extractors.enum_fuzzy import EnumFuzzyDefaults


def _envelope(commitment: str) -> dict:
    return {
        "portal_id": "test-portal",
        "external_id": "test-external",
        "canonical_url": "https://example.com/jobs/123",
        "content_hash": "sha256:test",
        "raw": {
            "title": "Test Job",
            "company": "Test Co",
            "commitment_blob": f"Type: {commitment}",
        },
    }


def _config() -> FieldMappingConfig:
    return FieldMappingConfig.model_validate({
        "fields": {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "company_name": [{"strategy": "jsonpath", "path": "raw.company"}],
            "employment_type": [
                {"strategy": "regex", "path": "raw.commitment_blob",
                 "pattern": r"Type:\s+(\S+)"},
            ],
        },
        "enum_mappings": {
            "employment_type": {
                "fuzzy": {"max_l_dist": 1, "min_length": 5},
                "mappings": {"Full-time": "full_time"},
            },
        },
    })


def test_post_extraction_fuzzy_canonicalization() -> None:
    pipeline = NormalizationPipeline(
        normalizer_version="test",
        enum_fuzzy_defaults=EnumFuzzyDefaults(max_l_dist=1, min_length=5),
    )
    result = pipeline.run(envelope=_envelope("Full-tyme"), config=_config())
    meta = result.extraction_metadata["employment_type"]
    assert meta["strategy"].endswith("+enum_mapping[fuzzy:dist=1]")
    assert meta["raw_value"] == "full_time" or meta["normalized_value"] == "full_time"


def test_post_extraction_exact_canonicalization() -> None:
    pipeline = NormalizationPipeline(normalizer_version="test")
    result = pipeline.run(envelope=_envelope("Full-time"), config=_config())
    meta = result.extraction_metadata["employment_type"]
    assert meta["strategy"].endswith("+enum_mapping[exact]")
```

- [ ] **Step 2: Run test to verify it fails initially, then passes**

Run: `pytest packages/normalization/tests/test_pipeline_post_extraction_canonicalization.py -v`
Expected: Both tests PASS (Task 6 already implemented the behavior; this just locks it in).

If they fail with `AssertionError` on the strategy suffix, the issue is upstream — re-read `_apply_enum_mapping` in `pipeline.py` and confirm Task 6 step 4(d) landed.

- [ ] **Step 3: Commit**

```bash
git add packages/normalization/tests/test_pipeline_post_extraction_canonicalization.py
git commit -m "Normalization (M2.2): regression test for fuzzy post-extraction canonicalization."
```

---

## Task 9: API settings, factory, worker, demo, `.env-example`

The normalization package now accepts `enum_fuzzy_defaults` but nothing constructs one from environment. This task wires `.env` → `Settings` → factory → pipeline.

**Files:**
- Modify: `apps/api/app/core/config.py`
- Modify: `apps/api/app/workers/normalization_tasks.py`
- Modify: `scripts/run_normalization_demo.py`
- Modify: `.env-example`

- [ ] **Step 1: Add settings fields**

Edit `apps/api/app/core/config.py`. Add two new fields to the `Settings` class (place them near the existing normalization-related fields, after `raw_artifact_root`):

```python
    # Normalization — fuzzy enum-mapping defaults (rapidfuzz Levenshtein distance).
    # Per-field/per-key overrides live in the portals YAML under
    # enum_mappings.<field>.fuzzy / enum_mappings.<field>.mappings.<key>.fuzzy.
    normalization_fuzzy_max_l_dist: int = 1
    normalization_fuzzy_min_length: int = 5
```

- [ ] **Step 2: Update the Celery worker**

Edit `apps/api/app/workers/normalization_tasks.py`. At the top of the file, add:

```python
from jobfitengine_normalization.extractors.enum_fuzzy import EnumFuzzyDefaults
```

Then locate the line:

```python
            pipeline = NormalizationPipeline(normalizer_version=normalizer_version)
```

Replace it with:

```python
            pipeline = NormalizationPipeline(
                normalizer_version=normalizer_version,
                enum_fuzzy_defaults=EnumFuzzyDefaults(
                    max_l_dist=settings.normalization_fuzzy_max_l_dist,
                    min_length=settings.normalization_fuzzy_min_length,
                ),
            )
```

- [ ] **Step 3: Update the demo script**

Edit `scripts/run_normalization_demo.py`. Inspect the existing imports and pipeline construction; both live near the top. The demo doesn't import the API's `Settings` (it runs as a standalone script), so it reads env vars via `os.getenv`.

At the top, alongside the existing `NormalizationPipeline` import:

```python
import os
from jobfitengine_normalization.extractors.enum_fuzzy import EnumFuzzyDefaults
```

Replace the existing:

```python
    pipeline = NormalizationPipeline(normalizer_version=NORMALIZER_VERSION)
```

with:

```python
    pipeline = NormalizationPipeline(
        normalizer_version=NORMALIZER_VERSION,
        enum_fuzzy_defaults=EnumFuzzyDefaults(
            max_l_dist=int(os.getenv("NORMALIZATION_FUZZY_MAX_L_DIST", "1")),
            min_length=int(os.getenv("NORMALIZATION_FUZZY_MIN_LENGTH", "5")),
        ),
    )
```

- [ ] **Step 4: Document the new env vars in `.env-example`**

Edit `.env-example`. Insert these lines between the `# Crawling` block and the `# Integration tests` block (or wherever a future reader will look for normalization config — there is no existing `# Normalization` block, so create one):

```
# Normalization
# Fuzzy enum-mapping defaults (rapidfuzz Levenshtein distance).
# Per-field/per-key overrides live in portals.yml under
# enum_mappings.<field>.fuzzy and enum_mappings.<field>.mappings.<key>.fuzzy.
NORMALIZATION_FUZZY_MAX_L_DIST=1
NORMALIZATION_FUZZY_MIN_LENGTH=5
```

- [ ] **Step 5: Verify nothing regressed**

Run the full normalization suite:

```bash
make test-normalization
```

Expected: All PASS.

Also smoke-test the demo wiring by importing the module (no need to actually scrape anything):

```bash
python -c "import scripts.run_normalization_demo as d; print(type(d).__name__)"
```

Expected: prints `module` with no traceback.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/core/config.py \
        apps/api/app/workers/normalization_tasks.py \
        scripts/run_normalization_demo.py \
        .env-example
git commit -m "Normalization (M2.2): wire fuzzy enum defaults through Settings + worker + demo."
```

---

## Task 10: Component README

Update the user-facing docs so future readers see M2.2 listed alongside M2 and M2.1, link to the spec, and find the `.env` knobs documented.

**Files:**
- Modify: `docs/components/normalization/README.md`

- [ ] **Step 1: Update the iteration table**

Edit `docs/components/normalization/README.md`. Find the iteration table near the top:

```markdown
> | Iteration | Spec | Plan |
> |---|---|---|
> | M2 (MVP) | [`2026-05-16-extraction-normalization-mvp-design.md`](../../superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md) | [`2026-05-16-extraction-normalization-mvp.md`](../../superpowers/plans/2026-05-16-extraction-normalization-mvp.md) |
> | M2.1 (recursive & iterative) | [`2026-05-17-recursive-iterative-extraction-design.md`](../../superpowers/specs/2026-05-17-recursive-iterative-extraction-design.md) | [`2026-05-17-recursive-iterative-extraction.md`](../../superpowers/plans/2026-05-17-recursive-iterative-extraction.md) |
```

Add an M2.2 row directly below:

```markdown
> | M2.2 (per-rule fuzzy enum matching) | [`2026-05-18-fuzzy-enum-matching-design.md`](../../superpowers/specs/2026-05-18-fuzzy-enum-matching-design.md) | [`2026-05-18-fuzzy-enum-matching.md`](../../superpowers/plans/2026-05-18-fuzzy-enum-matching.md) |
```

- [ ] **Step 2: Update the status note**

Find the status block above the iteration table:

```markdown
> **Status:**
> - **M2 (MVP):** implemented — package, canonical schema, persistence service,
>   Celery task, and demo script wired up and exercised against the seven
>   portal fixtures under `data/raw/ingestion/`.
> - **M2.1 (recursive & iterative extraction):** implemented.
>   Adds `extracted.<field>` path syntax, blank-aware iterative fall-through with
>   per-attempt provenance, and an `html_to_text` extractor.
```

Add an M2.2 bullet after M2.1:

```markdown
> - **M2.2 (per-rule fuzzy enum matching):** implemented.
>   `enum_mappings` blocks declare `fuzzy:` defaults at field level and `fuzzy:`
>   overrides per source key; the matcher is shared by the `enum_mapping`
>   strategy and the pipeline's post-extraction canonicalization step. Defaults
>   come from `NORMALIZATION_FUZZY_MAX_L_DIST` / `NORMALIZATION_FUZZY_MIN_LENGTH`
>   in `.env`.
```

- [ ] **Step 3: Update the `enum_mapping` row in the strategy table and the per-portal config sketch**

Find the strategy table row:

```markdown
| `enum_mapping` | Map portal-specific strings to canonical enums (with fuzzy fallback) | `employment_type`, `remote_policy`, `contract_term` |
```

Replace with:

```markdown
| `enum_mapping` | Map portal-specific strings to canonical enums (per-rule fuzzy distance, see [M2.2 spec](../../superpowers/specs/2026-05-18-fuzzy-enum-matching-design.md)) | `employment_type`, `remote_policy`, `contract_term` |
```

Find the YAML sketch under "Per-portal configuration" — specifically the `enum_mappings:` snippet:

```yaml
      enum_mappings:
        employment_type:
          Full-time: full_time
          Part-time: part_time
```

Replace with the M2.2 shape:

```yaml
      enum_mappings:
        employment_type:
          fuzzy: { max_l_dist: 1, min_length: 5 }   # optional; inherits .env defaults
          mappings:
            Full-time: full_time
            Part-time: part_time
```

Also update the prose sentence immediately after that snippet:

Before:

```markdown
Each entry in `fields` is an ordered fallback list — the pipeline tries strategies in order and stops on the first that returns a value (spec §8). Fuzzy enum matching is on by default (rapidfuzz, threshold 90), configurable per field.
```

After:

```markdown
Each entry in `fields` is an ordered fallback list — the pipeline tries strategies in order and stops on the first that returns a value (spec §8). Fuzzy enum matching is on by default (rapidfuzz Levenshtein distance, `max_l_dist=1` / `min_length=5`); per-rule overrides via `fuzzy:` blocks at the field or per-key level. See the [M2.2 spec](../../superpowers/specs/2026-05-18-fuzzy-enum-matching-design.md) for the full schema.
```

- [ ] **Step 4: Verify the doc still renders**

Run:

```bash
grep -n "M2.2" docs/components/normalization/README.md
grep -n "fuzzy" docs/components/normalization/README.md
```

Expected: M2.2 appears in the status note and the iteration table; fuzzy references include the M2.2 spec link.

- [ ] **Step 5: Commit**

```bash
git add docs/components/normalization/README.md
git commit -m "Normalization (M2.2): document per-rule fuzzy enum matching."
```

---

## Wrap-up checklist

After all ten tasks:

- [ ] `make test-normalization` is green.
- [ ] `make lint-normalization` is green.
- [ ] `git log --oneline` shows 10 new commits prefixed `Normalization (M2.2):`.
- [ ] The component README iteration table lists M2.2 alongside M2 and M2.1.
- [ ] `.env-example` documents the two new vars.
- [ ] No commit re-introduces the old `EnumMappingExtractor(mappings=..., fuzzy_threshold=...)` constructor signature.

If everything above is true, the branch is ready for code review.
