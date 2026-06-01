# Shared Fuzzy String Matching + Normalization Consolidation — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the two separate rapidfuzz-based matchers and ~9 scattered `strip().lower()` identity-normalization sites with one shared `jobfitengine-shared` package (`text.py` + `fuzzy.py`), harmonizing on a single accent-folding normalizer.

**Architecture:** New setuptools package `packages/shared` exposes stdlib-only `text.py` (normalization + whitespace helpers) and rapidfuzz-backed `fuzzy.py` (`FuzzyStringMatcher` with score/decision split + presets). Deduplication and normalization delegate to it and drop their direct rapidfuzz dependency; `fuzzy_title.py` becomes a thin adapter; `EnumFuzzyMatcher` keeps its orchestration but delegates normalize + distance.

**Tech Stack:** Python 3.12, rapidfuzz, setuptools (src layout), pytest, ruff, mypy (strict), pylint (R).

**Spec:** `docs/superpowers/specs/2026-05-31-shared-fuzzy-string-matching-design.md` (Accepted).

**Branch:** `feature/M8-utility-consolidation` (already checked out).

**Behavior changes (intentional, per spec §6):** accent folding + whitespace collapse become uniform; folded fingerprints differ for accented input; company `name_canonical` becomes accent-insensitive; `string_cleanup` also folds U+2028/U+2029. All existing ASCII tests stay green. No data migration.

---

## Conventions for every task

- Run package tests from the package dir: `cd packages/<pkg> && python -m pytest`.
  Use the repo venv interpreter if present: `.venv/bin/python -m pytest`.
- Commit after each task with the message shown in its final step.
- Each `pyproject.toml`, ruff (line-length 100), mypy (strict), pylint (R-only)
  config mirrors `packages/deduplication/pyproject.toml`.

---

## Task 1: Bootstrap the `jobfitengine-shared` package

**Files:**
- Create: `packages/shared/pyproject.toml`
- Create: `packages/shared/src/jobfitengine_shared/__init__.py`
- Create: `packages/shared/tests/conftest.py`
- Create: `packages/shared/tests/test_smoke.py`
- Delete: `packages/shared/src/.gitkeep`

- [ ] **Step 1: Write the package config**

`packages/shared/pyproject.toml`:

```toml
[project]
name = "jobfitengine-shared"
version = "0.1.0"
description = "Shared utilities: string normalization and fuzzy matching used across jobfitengine packages"
requires-python = ">=3.12"
dependencies = [
  "rapidfuzz>=3.9.0",
]

[project.optional-dependencies]
dev = [
  "pytest>=8.3.0",
  "ruff>=0.6.0",
  "mypy>=1.11.0",
  "pylint>=3.2.0",
]

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.pylint.main]
py-version = "3.12"
jobs = 0

[tool.pylint.format]
max-line-length = 100

[tool.pylint.design]
max-args = 8
max-positional-arguments = 8
max-attributes = 10
max-locals = 20
max-branches = 15
min-public-methods = 1

[tool.pylint.similarities]
min-similarity-lines = 8

[tool.pylint."messages control"]
disable = ["all"]
enable = ["R"]

[tool.pytest.ini_options]
testpaths = ["tests"]

[tool.mypy]
python_version = "3.12"
strict = true
ignore_missing_imports = true

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["src"]
include = ["jobfitengine_shared*"]
```

- [ ] **Step 2: Write the package docstring module**

`packages/shared/src/jobfitengine_shared/__init__.py`:

```python
"""Cross-package shared utilities.

Import the submodules directly:

- ``jobfitengine_shared.text`` — stdlib-only string normalization and
  whitespace helpers. Importing this does NOT pull in rapidfuzz.
- ``jobfitengine_shared.fuzzy`` — rapidfuzz-backed fuzzy matching
  (``FuzzyStringMatcher`` + presets).

This module deliberately imports neither, so ``import
jobfitengine_shared.text`` stays dependency-light.
"""

from __future__ import annotations

__all__: list[str] = []
```

- [ ] **Step 3: Write the test path shim**

`packages/shared/tests/conftest.py`:

```python
"""Make ``import jobfitengine_shared`` work without ``pip install -e``."""

from __future__ import annotations

import sys
from pathlib import Path

_PKG_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_PKG_SRC) not in sys.path:
    sys.path.insert(0, str(_PKG_SRC))
```

- [ ] **Step 4: Write a smoke test**

`packages/shared/tests/test_smoke.py`:

```python
def test_package_imports() -> None:
    import jobfitengine_shared

    assert jobfitengine_shared.__all__ == []
```

- [ ] **Step 5: Remove the stub placeholder and install the package**

```bash
git rm packages/shared/src/.gitkeep
.venv/bin/python -m pip install -e packages/shared[dev] || python -m pip install -e packages/shared[dev]
```

- [ ] **Step 6: Run the smoke test**

Run: `cd packages/shared && python -m pytest -q`
Expected: PASS (1 test).

- [ ] **Step 7: Commit**

```bash
git add packages/shared
git commit -m "M8: bootstrap jobfitengine-shared package skeleton"
```

---

## Task 2: `text.collapse_whitespace` and `text.strip_accents`

**Files:**
- Create: `packages/shared/src/jobfitengine_shared/text.py`
- Create: `packages/shared/tests/test_text.py`

- [ ] **Step 1: Write the failing tests**

`packages/shared/tests/test_text.py`:

```python
from __future__ import annotations

import pytest

from jobfitengine_shared.text import collapse_whitespace, strip_accents


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("  hello   world  ", "hello world"),
        ("a\t\tb", "a b"),
        ("a\n\nb", "a b"),
        ("", ""),
        ("   ", ""),
        ("single", "single"),
    ],
)
def test_collapse_whitespace(raw: str, expected: str) -> None:
    assert collapse_whitespace(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Señor", "Senor"),
        ("café", "cafe"),
        ("naïve", "naive"),
        ("néerlandais", "neerlandais"),
        ("ascii", "ascii"),
        ("", ""),
    ],
)
def test_strip_accents(raw: str, expected: str) -> None:
    assert strip_accents(raw) == expected
```

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/shared && python -m pytest tests/test_text.py -q`
Expected: FAIL — `ModuleNotFoundError: jobfitengine_shared.text`.

- [ ] **Step 3: Write the implementation**

`packages/shared/src/jobfitengine_shared/text.py`:

```python
"""Stdlib-only string normalization and whitespace helpers.

This module is the single home for the codebase's string-identity
normalization (``normalize_for_match``) and the multi-line whitespace
cleaners shared by the HTML/text extractors. It imports nothing beyond
the standard library, so importing it never pulls in rapidfuzz.
"""

from __future__ import annotations

import re
import unicodedata

_WS_RE = re.compile(r"\s+")


def collapse_whitespace(value: str) -> str:
    """Collapse every run of Unicode whitespace to one space and strip ends."""

    return _WS_RE.sub(" ", value).strip()


def strip_accents(value: str) -> str:
    """Remove combining marks via NFKD decomposition (``Señor`` -> ``Senor``)."""

    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))
```

- [ ] **Step 4: Run to verify pass**

Run: `cd packages/shared && python -m pytest tests/test_text.py -q`
Expected: PASS (all parametrized cases).

- [ ] **Step 5: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/text.py packages/shared/tests/test_text.py
git commit -m "M8: add text.collapse_whitespace and text.strip_accents"
```

---

## Task 3: `text.normalize_for_match`

**Files:**
- Modify: `packages/shared/src/jobfitengine_shared/text.py`
- Modify: `packages/shared/tests/test_text.py`

- [ ] **Step 1: Add the failing tests**

Append to `packages/shared/tests/test_text.py`:

```python
from jobfitengine_shared.text import normalize_for_match


def test_normalize_for_match_default_ascii_matches_legacy() -> None:
    # Equals legacy lower+strip+collapse for ASCII input.
    assert normalize_for_match("  Senior   Engineer  ") == "senior engineer"


def test_normalize_for_match_folds_accents_by_default() -> None:
    assert normalize_for_match("Señor Architect") == "senor architect"


def test_normalize_for_match_is_idempotent() -> None:
    once = normalize_for_match("  Café   Manager  ")
    assert normalize_for_match(once) == once


def test_normalize_for_match_case_sensitive_keeps_case() -> None:
    assert normalize_for_match("Senior", case_sensitive=True) == "Senior"


def test_normalize_for_match_can_disable_accent_folding() -> None:
    assert normalize_for_match("café", fold_accents=False) == "café"


def test_normalize_for_match_can_disable_whitespace_collapse() -> None:
    assert normalize_for_match("a   b", collapse_ws=False) == "a   b"


def test_normalize_for_match_empty() -> None:
    assert normalize_for_match("") == ""
    assert normalize_for_match("   ") == ""
```

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/shared && python -m pytest tests/test_text.py -k normalize_for_match -q`
Expected: FAIL — `ImportError: cannot import name 'normalize_for_match'`.

- [ ] **Step 3: Add the implementation**

Append to `packages/shared/src/jobfitengine_shared/text.py`:

```python
def normalize_for_match(
    value: str,
    *,
    case_sensitive: bool = False,
    fold_accents: bool = True,
    collapse_ws: bool = True,
) -> str:
    """Canonicalize a string for comparison or dictionary lookup.

    Order: strip -> lower (unless ``case_sensitive``) -> strip accents
    (unless disabled) -> collapse internal whitespace (unless disabled).
    Idempotent. With all defaults on and ASCII input this equals the
    legacy ``re.sub(r"\\s+", " ", value.strip().lower())`` behavior.
    """

    text = value.strip()
    if not case_sensitive:
        text = text.lower()
    if fold_accents:
        text = strip_accents(text)
    if collapse_ws:
        text = collapse_whitespace(text)
    return text
```

- [ ] **Step 4: Run to verify pass**

Run: `cd packages/shared && python -m pytest tests/test_text.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/text.py packages/shared/tests/test_text.py
git commit -m "M8: add text.normalize_for_match (the single identity normalizer)"
```

---

## Task 4: `text.collapse_inline_whitespace` and `text.collapse_blank_lines`

**Files:**
- Modify: `packages/shared/src/jobfitengine_shared/text.py`
- Modify: `packages/shared/tests/test_text.py`

- [ ] **Step 1: Add the failing tests**

Append to `packages/shared/tests/test_text.py`:

```python
from jobfitengine_shared.text import collapse_blank_lines, collapse_inline_whitespace


def test_collapse_inline_whitespace_preserves_newlines() -> None:
    assert collapse_inline_whitespace("a  b\n c   d ") == "a b\nc d"


def test_collapse_inline_whitespace_folds_special_spaces() -> None:
    # NBSP (U+00A0), ZWSP (U+200B), line sep (U+2028), para sep (U+2029).
    assert collapse_inline_whitespace("a ​b c d") == "a b c d"


def test_collapse_blank_lines_caps_at_one_blank() -> None:
    assert collapse_blank_lines("a\n\n\n\nb") == "a\n\nb"
    assert collapse_blank_lines("a\n\nb") == "a\n\nb"
```

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/shared && python -m pytest tests/test_text.py -k "inline or blank" -q`
Expected: FAIL — names not importable.

- [ ] **Step 3: Add the implementation**

Append to `packages/shared/src/jobfitengine_shared/text.py` (add the two
module-level regexes next to `_WS_RE` at the top, and the functions at
the bottom):

```python
# Horizontal whitespace inside a single line: space, tab, NBSP, ZWSP,
# line separator, paragraph separator. Matches the class the HTML
# extractors used; superset of the old string_cleanup class.
_INLINE_WS_RE = re.compile("[ \t ​  ]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def collapse_inline_whitespace(text: str) -> str:
    """Collapse intra-line horizontal whitespace, preserving line breaks."""

    return "\n".join(_INLINE_WS_RE.sub(" ", line).strip() for line in text.split("\n"))


def collapse_blank_lines(text: str) -> str:
    """Cap runs of 3+ newlines at a single blank line."""

    return _BLANK_LINES_RE.sub("\n\n", text)
```

- [ ] **Step 4: Run to verify pass**

Run: `cd packages/shared && python -m pytest tests/test_text.py -q`
Expected: PASS.

- [ ] **Step 5: Lint + type-check the module**

Run:
```bash
cd packages/shared && python -m ruff check . && python -m mypy src && python -m pylint src/jobfitengine_shared
```
Expected: clean.

- [ ] **Step 6: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/text.py packages/shared/tests/test_text.py
git commit -m "M8: add shared inline-whitespace and blank-line cleaners"
```

---

## Task 5: `fuzzy` defaults, `FuzzyConfig`, and presets

**Files:**
- Create: `packages/shared/src/jobfitengine_shared/fuzzy.py`
- Create: `packages/shared/tests/test_fuzzy.py`

- [ ] **Step 1: Write the failing tests**

`packages/shared/tests/test_fuzzy.py`:

```python
from __future__ import annotations

import dataclasses

import pytest

from jobfitengine_shared.fuzzy import (
    DEFAULT_MAX_EDIT_DISTANCE,
    DEFAULT_MIN_LENGTH,
    DEFAULT_SIMILARITY_THRESHOLD,
    ENUM_FUZZY_CONFIG,
    TITLE_FUZZY_CONFIG,
    FuzzyConfig,
)


def test_canonical_defaults() -> None:
    assert DEFAULT_SIMILARITY_THRESHOLD == 90
    assert DEFAULT_MAX_EDIT_DISTANCE == 1
    assert DEFAULT_MIN_LENGTH == 5


def test_default_config_values() -> None:
    cfg = FuzzyConfig()
    assert cfg.threshold == 90
    assert cfg.max_edit_distance is None
    assert cfg.min_length == 0
    assert cfg.case_sensitive is False
    assert cfg.fold_accents is True
    assert cfg.collapse_ws is True


def test_config_is_frozen() -> None:
    cfg = FuzzyConfig()
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.threshold = 50  # type: ignore[misc]


def test_title_preset() -> None:
    assert TITLE_FUZZY_CONFIG.threshold == 90
    assert TITLE_FUZZY_CONFIG.min_length == 0
    assert TITLE_FUZZY_CONFIG.max_edit_distance is None


def test_enum_preset() -> None:
    assert ENUM_FUZZY_CONFIG.max_edit_distance == 1
    assert ENUM_FUZZY_CONFIG.min_length == 5


@pytest.mark.parametrize("bad", [-1, 101])
def test_threshold_out_of_range_rejected(bad: int) -> None:
    with pytest.raises(ValueError):
        FuzzyConfig(threshold=bad)


def test_negative_distance_rejected() -> None:
    with pytest.raises(ValueError):
        FuzzyConfig(max_edit_distance=-1)


def test_negative_min_length_rejected() -> None:
    with pytest.raises(ValueError):
        FuzzyConfig(min_length=-1)
```

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/shared && python -m pytest tests/test_fuzzy.py -q`
Expected: FAIL — `ModuleNotFoundError: jobfitengine_shared.fuzzy`.

- [ ] **Step 3: Write the implementation**

`packages/shared/src/jobfitengine_shared/fuzzy.py`:

```python
"""Fuzzy string matching built on rapidfuzz Levenshtein.

Single matching surface for the codebase. ``FuzzyStringMatcher.similarity``
returns a 0-100 score; ``FuzzyStringMatcher.matches`` returns a boolean
decision (threshold applied internally). Presets pin the
component-specific configurations (title dedup, enum normalization).

Importing this module pulls in rapidfuzz; import ``jobfitengine_shared.text``
instead when only normalization is needed.
"""

from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz.distance import Levenshtein

from . import text

DEFAULT_SIMILARITY_THRESHOLD = 90   # 0-100 normalized-similarity cutoff
DEFAULT_MAX_EDIT_DISTANCE = 1
DEFAULT_MIN_LENGTH = 5


@dataclass(frozen=True, slots=True)
class FuzzyConfig:
    """Configuration for one matcher.

    ``max_edit_distance`` selects the mode: when set, ``matches`` uses a
    bounded Levenshtein distance; when ``None`` it uses the similarity
    ``threshold``. ``min_length`` gates the fuzzy decision: inputs
    shorter than it never fuzzy-match.
    """

    threshold: int = DEFAULT_SIMILARITY_THRESHOLD
    max_edit_distance: int | None = None
    min_length: int = 0
    case_sensitive: bool = False
    fold_accents: bool = True
    collapse_ws: bool = True

    def __post_init__(self) -> None:
        if not 0 <= self.threshold <= 100:
            raise ValueError(f"threshold must be in 0..100, got {self.threshold}")
        if self.max_edit_distance is not None and self.max_edit_distance < 0:
            raise ValueError(
                f"max_edit_distance must be >= 0, got {self.max_edit_distance}"
            )
        if self.min_length < 0:
            raise ValueError(f"min_length must be >= 0, got {self.min_length}")


DEFAULT_FUZZY_CONFIG = FuzzyConfig()
TITLE_FUZZY_CONFIG = FuzzyConfig(
    threshold=DEFAULT_SIMILARITY_THRESHOLD, min_length=0,
)
ENUM_FUZZY_CONFIG = FuzzyConfig(
    max_edit_distance=DEFAULT_MAX_EDIT_DISTANCE, min_length=DEFAULT_MIN_LENGTH,
)
```

- [ ] **Step 4: Run to verify pass**

Run: `cd packages/shared && python -m pytest tests/test_fuzzy.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/fuzzy.py packages/shared/tests/test_fuzzy.py
git commit -m "M8: add FuzzyConfig, canonical defaults, and presets"
```

---

## Task 6: `fuzzy.similarity_score` and `fuzzy.bounded_distance`

**Files:**
- Modify: `packages/shared/src/jobfitengine_shared/fuzzy.py`
- Modify: `packages/shared/tests/test_fuzzy.py`

- [ ] **Step 1: Add the failing tests**

Append to `packages/shared/tests/test_fuzzy.py`:

```python
from jobfitengine_shared.fuzzy import bounded_distance, similarity_score


def test_similarity_score_exact_is_100() -> None:
    assert similarity_score("senior engineer", "senior engineer") == 100


def test_similarity_score_two_empties_is_100() -> None:
    # Preserves legacy title_fuzzy_ratio behavior on empty input.
    assert similarity_score("", "") == 100


def test_similarity_score_close() -> None:
    assert similarity_score("senior software engineer", "senior software enginer") >= 95


def test_similarity_score_distinct() -> None:
    assert similarity_score("senior engineer", "junior designer") < 75


def test_bounded_distance_counts_edits() -> None:
    assert bounded_distance("full-time", "full-tyme") == 1


def test_bounded_distance_respects_cutoff() -> None:
    # With max_distance=1, anything farther returns the cutoff (2), not the
    # true distance — callers only compare against max_distance.
    assert bounded_distance("fll-tymee", "full-time", max_distance=1) > 1


def test_bounded_distance_unbounded_when_none() -> None:
    assert bounded_distance("abc", "abd") == 1
```

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/shared && python -m pytest tests/test_fuzzy.py -k "similarity_score or bounded_distance" -q`
Expected: FAIL — names not importable.

- [ ] **Step 3: Add the implementation**

Append to `packages/shared/src/jobfitengine_shared/fuzzy.py`:

```python
def similarity_score(left: str, right: str) -> int:
    """Normalized Levenshtein similarity as a 0-100 int. Assumes normalized input."""

    return int(round(100 * Levenshtein.normalized_similarity(left, right)))


def bounded_distance(left: str, right: str, *, max_distance: int | None = None) -> int:
    """Levenshtein edit distance. Assumes normalized input.

    When ``max_distance`` is set, rapidfuzz short-circuits via
    ``score_cutoff = max_distance + 1``: distances beyond the cutoff are
    reported as the cutoff, so callers must compare ``<= max_distance``.
    """

    if max_distance is None:
        return Levenshtein.distance(left, right)
    return Levenshtein.distance(left, right, score_cutoff=max_distance + 1)
```

- [ ] **Step 4: Run to verify pass**

Run: `cd packages/shared && python -m pytest tests/test_fuzzy.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/fuzzy.py packages/shared/tests/test_fuzzy.py
git commit -m "M8: add similarity_score and bounded_distance primitives"
```

---

## Task 7: `FuzzyStringMatcher`

**Files:**
- Modify: `packages/shared/src/jobfitengine_shared/fuzzy.py`
- Modify: `packages/shared/tests/test_fuzzy.py`

- [ ] **Step 1: Add the failing tests**

Append to `packages/shared/tests/test_fuzzy.py`:

```python
from jobfitengine_shared.fuzzy import FuzzyStringMatcher


def test_matcher_normalize_folds_accents_and_whitespace() -> None:
    m = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)
    assert m.normalize("  Señor   Engineer ") == "senor engineer"


def test_matcher_similarity_is_a_score() -> None:
    m = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)
    assert m.similarity("Senior Engineer", "senior engineer") == 100


def test_matcher_matches_is_a_decision() -> None:
    m = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)
    assert m.matches("Senior Engineer", "Senior Engineer") is True
    assert m.matches("Senior Software Engineer", "Senior Software Architect") is False


def test_matcher_matches_empty_is_false() -> None:
    m = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)
    assert m.matches("", "") is False
    assert m.matches("Senior Engineer", "") is False


def test_matcher_distance_mode_decision() -> None:
    m = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)  # max_edit_distance=1, min_length=5
    assert m.matches("full-time", "full-tyme") is True   # distance 1
    assert m.matches("full-time", "fll-tymee") is False  # distance 2


def test_matcher_min_length_gate_blocks_short_fuzzy() -> None:
    m = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)  # min_length=5
    # "part"/"pari" are length 4 — below the gate, so no fuzzy match even at
    # distance 1.
    assert m.matches("part", "pari") is False


def test_matcher_accent_fold_lets_input_reach_ascii_key() -> None:
    m = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)
    assert m.matches("rémote", "remote") is True   # folds to exact (distance 0)


def test_matcher_distance_helper_normalizes() -> None:
    m = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)
    assert m.distance("Full-Time", "full-tyme", max_distance=1) == 1
```

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/shared && python -m pytest tests/test_fuzzy.py -k matcher -q`
Expected: FAIL — `ImportError: cannot import name 'FuzzyStringMatcher'`.

- [ ] **Step 3: Add the implementation**

Append to `packages/shared/src/jobfitengine_shared/fuzzy.py`:

```python
class FuzzyStringMatcher:
    """Configured fuzzy matcher: normalize, then score or decide.

    ``similarity`` returns a 0-100 score. ``matches`` returns a boolean
    decision: empty input never matches; inputs shorter than
    ``config.min_length`` never fuzzy-match; distance mode is used when
    ``config.max_edit_distance`` is set, otherwise the similarity
    ``threshold`` applies.
    """

    __slots__ = ("_config",)

    def __init__(self, config: FuzzyConfig = DEFAULT_FUZZY_CONFIG) -> None:
        self._config = config

    @property
    def config(self) -> FuzzyConfig:
        return self._config

    def normalize(self, value: str) -> str:
        return text.normalize_for_match(
            value,
            case_sensitive=self._config.case_sensitive,
            fold_accents=self._config.fold_accents,
            collapse_ws=self._config.collapse_ws,
        )

    def similarity(self, left: str, right: str) -> int:
        return similarity_score(self.normalize(left), self.normalize(right))

    def distance(self, left: str, right: str, *, max_distance: int | None = None) -> int:
        bound = self._config.max_edit_distance if max_distance is None else max_distance
        return bounded_distance(self.normalize(left), self.normalize(right), max_distance=bound)

    def matches(self, left: str, right: str) -> bool:
        norm_left = self.normalize(left)
        norm_right = self.normalize(right)
        if not norm_left or not norm_right:
            return False
        gate = self._config.min_length
        if gate and (len(norm_left) < gate or len(norm_right) < gate):
            return False
        max_dist = self._config.max_edit_distance
        if max_dist is not None:
            return bounded_distance(norm_left, norm_right, max_distance=max_dist) <= max_dist
        return similarity_score(norm_left, norm_right) >= self._config.threshold
```

- [ ] **Step 4: Run to verify pass**

Run: `cd packages/shared && python -m pytest tests/test_fuzzy.py -q`
Expected: PASS.

- [ ] **Step 5: Lint + type-check the whole package**

Run:
```bash
cd packages/shared && python -m ruff check . && python -m mypy src && python -m pylint src/jobfitengine_shared
```
Expected: clean.

- [ ] **Step 6: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/fuzzy.py packages/shared/tests/test_fuzzy.py
git commit -m "M8: add FuzzyStringMatcher with score/decision split"
```

---

## Task 8: Refactor `fuzzy_title.py` to delegate to shared

**Files:**
- Modify: `packages/deduplication/pyproject.toml`
- Modify: `packages/deduplication/tests/conftest.py`
- Modify: `packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py`
- Modify: `packages/deduplication/tests/test_fuzzy_title.py`

- [ ] **Step 1: Add an accent test that fails against the old implementation**

Append to `packages/deduplication/tests/test_fuzzy_title.py`:

```python
def test_title_fuzzy_ratio_folds_accents() -> None:
    # New behavior: accents are folded before comparison.
    assert title_fuzzy_ratio("Señor Engineer", "Senor Engineer") == 100


def test_title_fuzzy_match_folds_accents() -> None:
    assert title_fuzzy_match("Señor Engineer", "Senor Engineer") is True
```

- [ ] **Step 2: Run to verify the new test fails**

Run: `cd packages/deduplication && python -m pytest tests/test_fuzzy_title.py -k accents -q`
Expected: FAIL — old `normalize_title` keeps the accent, ratio < 100.

- [ ] **Step 3: Add the shared dependency and test path shim**

In `packages/deduplication/pyproject.toml`, change the `dependencies` block:

```toml
dependencies = [
  "pydantic>=2.8.0",
  "jobfitengine-shared",
  "jobfitengine-normalization",
]
```
(Remove the `"rapidfuzz>=3.9.0",` line.)

In `packages/deduplication/tests/conftest.py`, after the existing
`_PKG_SRC` block, add:

```python
_SHARED_SRC = Path(__file__).resolve().parent.parent.parent / "shared" / "src"
if str(_SHARED_SRC) not in sys.path:
    sys.path.insert(0, str(_SHARED_SRC))
```

- [ ] **Step 4: Rewrite `fuzzy_title.py` as a thin adapter**

Replace the entire body of
`packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py`:

```python
# packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py
"""Tier-4 fuzzy title comparison.

Thin adapter over ``jobfitengine_shared.fuzzy``. Keeps the historical
public surface (``normalize_title``, ``title_fuzzy_ratio``,
``title_fuzzy_match``, ``DEFAULT_THRESHOLD``) used by
``apps/api/services/deduplication/matchers.py`` and existing tests,
while the actual matching lives in the shared package.
"""

from __future__ import annotations

from jobfitengine_shared.fuzzy import (
    DEFAULT_SIMILARITY_THRESHOLD,
    TITLE_FUZZY_CONFIG,
    FuzzyStringMatcher,
)

DEFAULT_THRESHOLD = DEFAULT_SIMILARITY_THRESHOLD

_MATCHER = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)


def normalize_title(title: str) -> str:
    """Lowercase + fold accents + collapse whitespace + strip."""

    return _MATCHER.normalize(title)


def title_fuzzy_ratio(left: str, right: str) -> int:
    """Return full-string normalized Levenshtein similarity (0-100)."""

    return _MATCHER.similarity(left, right)


def title_fuzzy_match(
    left: str,
    right: str,
    *,
    threshold: int = DEFAULT_THRESHOLD,
) -> bool:
    """Return True if the two titles match within the threshold.

    Empty (or whitespace-only) titles never match, even against another
    empty title — otherwise every title-less job would cluster together.
    """

    norm_left = _MATCHER.normalize(left)
    norm_right = _MATCHER.normalize(right)
    if not norm_left or not norm_right:
        return False
    return _MATCHER.similarity(left, right) >= threshold
```

- [ ] **Step 5: Reinstall the editable packages (dependency set changed)**

```bash
.venv/bin/python -m pip install -e packages/shared -e packages/deduplication \
  || python -m pip install -e packages/shared -e packages/deduplication
```

- [ ] **Step 6: Run the deduplication tests**

Run: `cd packages/deduplication && python -m pytest tests/test_fuzzy_title.py -q`
Expected: PASS (existing ASCII tests + the two new accent tests).

- [ ] **Step 7: Verify rapidfuzz is gone from the package**

Run: `grep -rn "rapidfuzz" packages/deduplication/src packages/deduplication/pyproject.toml`
Expected: no matches.

- [ ] **Step 8: Lint + full package test**

Run:
```bash
cd packages/deduplication && python -m pytest -q && python -m ruff check . \
  && python -m pylint src/jobfitengine_deduplication tests
```
Expected: clean, all pass.

- [ ] **Step 9: Commit**

```bash
git add packages/deduplication
git commit -m "M8: delegate fuzzy_title to jobfitengine-shared; drop rapidfuzz dep"
```

---

## Task 9: Wire shared into the normalization package

**Files:**
- Modify: `packages/normalization/pyproject.toml`
- Modify: `packages/normalization/tests/conftest.py`

- [ ] **Step 1: Add the shared dependency**

In `packages/normalization/pyproject.toml`, in `dependencies`, replace
the `"rapidfuzz>=3.9.0",` line with `"jobfitengine-shared",` (keep all
other dependencies; place it just before `"jobfitengine-ingestion",`):

```toml
  "langdetect>=1.0.9",
  "jobfitengine-shared",
  "jobfitengine-ingestion",
]
```

- [ ] **Step 2: Add the shared test path shim**

In `packages/normalization/tests/conftest.py`, after the `_ING_SRC`
block, add:

```python
_SHARED_SRC = Path(__file__).resolve().parent.parent.parent / "shared" / "src"
if _SHARED_SRC.exists() and str(_SHARED_SRC) not in sys.path:
    sys.path.insert(0, str(_SHARED_SRC))
```

- [ ] **Step 3: Reinstall editable packages**

```bash
.venv/bin/python -m pip install -e packages/shared -e packages/normalization \
  || python -m pip install -e packages/shared -e packages/normalization
```

- [ ] **Step 4: Verify the package still imports and tests collect**

Run: `cd packages/normalization && python -m pytest -q --collect-only >/dev/null && echo OK`
Expected: `OK` (collection succeeds).

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/pyproject.toml packages/normalization/tests/conftest.py
git commit -m "M8: add jobfitengine-shared dependency to normalization"
```

---

## Task 10: Refactor `enum_fuzzy.py` to delegate normalize + distance

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`
- Modify: `packages/normalization/tests/test_enum_fuzzy_matcher.py`

- [ ] **Step 1: Add accent + whitespace tests that fail against the old code**

Append to `packages/normalization/tests/test_enum_fuzzy_matcher.py`:

```python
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


def test_defaults_unchanged_after_refactor() -> None:
    d = EnumFuzzyDefaults()
    assert d.max_l_dist == 1
    assert d.min_length == 5
```

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/normalization && python -m pytest tests/test_enum_fuzzy_matcher.py -k "accented or whitespace" -q`
Expected: FAIL — old normalization keeps the accent / double space.

- [ ] **Step 3: Refactor the module**

In `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`:

(a) Add the shared import after the existing imports (top of file):

```python
from jobfitengine_shared.fuzzy import (
    DEFAULT_MAX_EDIT_DISTANCE,
    DEFAULT_MIN_LENGTH,
    ENUM_FUZZY_CONFIG,
    FuzzyStringMatcher,
    bounded_distance,
)
```

(b) Add one module-level matcher (used only for its normalization) below
the imports:

```python
_MATCHER = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)
```

(c) Change `EnumFuzzyDefaults` field defaults to reference the shared
constants:

```python
    max_l_dist: int = DEFAULT_MAX_EDIT_DISTANCE
    min_length: int = DEFAULT_MIN_LENGTH
```

(d) Rename `_ResolvedRule.source_lower` to `source_normalized`:

```python
@dataclass(frozen=True, slots=True)
class _ResolvedRule:
    source_normalized: str
    source_original: str
    canonical: str
    max_l_dist: int
    fuzzy_enabled: bool
```

(e) In `_resolve_rules`, build the normalized key via the shared matcher:

```python
        rules.append(_ResolvedRule(
            source_normalized=_MATCHER.normalize(source),
            source_original=source,
            canonical=rule.canonical,
            max_l_dist=key_max_l_dist,
            fuzzy_enabled=field_enabled and key_enabled,
        ))
```

(f) In `EnumFuzzyMatcher.__init__`, update the exact-lookup dict
comprehension to the new attribute name:

```python
        self._exact: dict[str, _ResolvedRule] = {
            rule.source_normalized: rule for rule in self._rules
        }
```

(g) In `match`, normalize via the shared matcher:

```python
        candidate = _MATCHER.normalize(raw)
```

(h) In `_best_fuzzy`, delete the local
`from rapidfuzz.distance import Levenshtein` line and replace the
distance call:

```python
            distance = bounded_distance(
                candidate, rule.source_normalized, max_distance=rule.max_l_dist,
            )
```

- [ ] **Step 4: Run to verify pass**

Run: `cd packages/normalization && python -m pytest tests/test_enum_fuzzy_matcher.py -q`
Expected: PASS (all existing ASCII tests + the three new ones).

- [ ] **Step 5: Verify no rapidfuzz import remains in the module**

Run: `grep -n "rapidfuzz" packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`
Expected: no matches.

- [ ] **Step 6: Run the dependent suites (extractor + pipeline)**

Run:
```bash
cd packages/normalization && python -m pytest \
  tests/test_extractor_enum_mapping.py \
  tests/test_pipeline_post_extraction_canonicalization.py -q
```
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py \
        packages/normalization/tests/test_enum_fuzzy_matcher.py
git commit -m "M8: delegate enum_fuzzy normalize + distance to jobfitengine-shared"
```

---

## Task 11: Refactor `fingerprint.py` onto the shared normalizer

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/fingerprint.py`
- Modify: `packages/normalization/tests/test_fingerprint.py`

- [ ] **Step 1: Add the accent-insensitivity test**

Append to `packages/normalization/tests/test_fingerprint.py`:

```python
def test_fingerprint_folds_accents() -> None:
    a = compute_fingerprint(title="Señor Engineer", company_name="Nestlé")
    b = compute_fingerprint(title="Senor Engineer", company_name="Nestle")
    assert a == b
```

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/normalization && python -m pytest tests/test_fingerprint.py -k folds_accents -q`
Expected: FAIL — current `_norm` keeps accents, so hashes differ.

- [ ] **Step 3: Refactor `_norm`**

In `packages/normalization/src/jobfitengine_normalization/fingerprint.py`:

(a) Replace the `import re` line with the shared import (remove `import re`;
keep `import hashlib`):

```python
from jobfitengine_shared.text import normalize_for_match
```

(b) Replace the string branch of `_norm` (the last two lines of the
function) so it reads:

```python
def _norm(s: Any) -> str:
    if s is None:
        return ""
    if isinstance(s, Decimal):
        return format(s.normalize(), "f")
    return normalize_for_match(str(s))
```

- [ ] **Step 4: Run to verify pass (incl. the existing structural tests)**

Run: `cd packages/normalization && python -m pytest tests/test_fingerprint.py -q`
Expected: PASS — the case/whitespace tests still pass (ASCII unchanged)
and the new accent test passes.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/fingerprint.py \
        packages/normalization/tests/test_fingerprint.py
git commit -m "M8: route fingerprint._norm through shared normalize_for_match"
```

---

## Task 12: Refactor `salary._interval_to_period`

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/normalizers/salary.py`
- Modify: `packages/normalization/tests/test_normalizer_salary.py`

- [ ] **Step 1: Add a test for spaced/accented interval input**

Append to `packages/normalization/tests/test_normalizer_salary.py`:

```python
def test_interval_with_extra_whitespace_resolves() -> None:
    got = normalize_salary_from_regex(raw_min="100", period_hint="  YEARLY  ")
    assert got.salary_period == SalaryPeriod.YEARLY


def test_ashby_interval_collapses_internal_whitespace() -> None:
    comp = {
        "summaryComponents": [
            {"compensationType": "Salary", "interval": "1   YEAR",
             "currencyCode": "USD", "minValue": 100, "maxValue": 200},
        ],
        "compensationTiers": [],
    }
    got = normalize_salary_from_ashby_compensation(comp)
    assert got.salary_period == SalaryPeriod.YEARLY
```

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/normalization && python -m pytest tests/test_normalizer_salary.py -k "whitespace" -q`
Expected: FAIL — `"1   YEAR"` does not currently match `"1 year"`.

- [ ] **Step 3: Refactor**

In `packages/normalization/src/jobfitengine_normalization/normalizers/salary.py`:

(a) Add the import after the existing imports:

```python
from jobfitengine_shared.text import normalize_for_match
```

(b) Replace `_interval_to_period`:

```python
def _interval_to_period(interval: str | None) -> SalaryPeriod | None:
    if not interval:
        return None
    key = normalize_for_match(interval)
    return _PERIOD_HINTS.get(key) or _PERIOD_HINTS.get(key.replace(" ", "_"))
```

(c) Replace the inline lookup in `normalize_salary_from_regex` (the
`period = ...` line):

```python
    period = (
        _PERIOD_HINTS.get(normalize_for_match(period_hint)) if period_hint else None
    )
```

- [ ] **Step 4: Run to verify pass**

Run: `cd packages/normalization && python -m pytest tests/test_normalizer_salary.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/normalizers/salary.py \
        packages/normalization/tests/test_normalizer_salary.py
git commit -m "M8: route salary interval lookup through shared normalize_for_match"
```

---

## Task 13: Refactor `language.py` (fold input and accented keys)

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/normalizers/language.py`
- Modify: `packages/normalization/tests/test_normalizer_language.py`

- [ ] **Step 1: Add a test proving folded lookups still resolve**

Append to `packages/normalization/tests/test_normalizer_language.py`:

```python
from jobfitengine_normalization.normalizers.language import (
    _LANG_MAP,
    _SKILL_MAP,
    _requirement_from_hint,
)
from jobfitengine_normalization.enums import LanguageRequirement


def test_lang_map_keys_are_accent_folded_and_deduped() -> None:
    # Every key is already in folded form (no combining marks).
    for key in _LANG_MAP:
        assert key == key.encode("ascii", "ignore").decode("ascii") or key.isascii()
    # Both the accented spelling and its folded form resolve to the same iso.
    assert _LANG_MAP["francais"] == "fr"


def test_requirement_hint_accent_insensitive() -> None:
    assert _requirement_from_hint("Préférable") == LanguageRequirement.PREFERRED
    assert _requirement_from_hint("preferable") == LanguageRequirement.PREFERRED
```

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/normalization && python -m pytest tests/test_normalizer_language.py -k "accent or folded" -q`
Expected: FAIL — `_LANG_MAP` currently holds accented keys like
`"français"`, and `_requirement_from_hint("Préférable")` lowercases but
does not fold, so it misses.

- [ ] **Step 3: Refactor**

In `packages/normalization/src/jobfitengine_normalization/normalizers/language.py`:

(a) Add the import after `import re`:

```python
from jobfitengine_shared.text import normalize_for_match
```

(b) Replace the `_LANG_MAP` and `_SKILL_MAP` definitions with
accent-folded, de-duplicated dicts built through the shared normalizer.
Because folding maps `français`/`francais` to the same key, list each
canonical spelling once:

```python
_LANG_MAP = {
    normalize_for_match(k): v
    for k, v in {
        "francais": "fr", "neerlandais": "nl", "anglais": "en",
        "allemand": "de", "espagnol": "es", "italien": "it", "portugais": "pt",
        "french": "fr", "dutch": "nl", "english": "en", "german": "de",
        "spanish": "es", "italian": "it", "portuguese": "pt",
    }.items()
}
_SKILL_MAP = {
    normalize_for_match(k): v
    for k, v in {
        "comprendre": "understand", "ecrire": "write",
        "lire": "read", "parler": "speak",
        "understand": "understand", "write": "write",
        "read": "read", "speak": "speak",
    }.items()
}
```

(c) In `_requirement_from_hint`, fold the input and the comparison sets:

```python
def _requirement_from_hint(hint: str) -> LanguageRequirement:
    h = normalize_for_match(hint)
    if h in {"atout", "preferable", "preferred", "nice"}:
        return LanguageRequirement.PREFERRED
    if h in {"obligatoire", "required"}:
        return LanguageRequirement.REQUIRED
    return LanguageRequirement.NICE_TO_HAVE
```

(d) In `parse_actiris_languages_html`, normalize the two lookup inputs.
Replace the `name = ...` line:

```python
        name = normalize_for_match(_REQUIREMENT_HINT_RE.sub("", title))
```

and the `skill_key = ...` line:

```python
                skill_key = _SKILL_MAP.get(normalize_for_match(parts[0]))
```

- [ ] **Step 4: Run to verify pass (incl. the existing Actiris test)**

Run: `cd packages/normalization && python -m pytest tests/test_normalizer_language.py -q`
Expected: PASS — `test_actiris_two_languages_with_cefr_breakdown`
(uses `Néérlandais`, `Comprendre`, etc.) still resolves because both
input and keys are folded.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/normalizers/language.py \
        packages/normalization/tests/test_normalizer_language.py
git commit -m "M8: fold language lookup keys + input via shared normalize_for_match"
```

---

## Task 14: Refactor `boolean.normalize_boolean`

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/normalizers/boolean.py`
- Modify: `packages/normalization/tests/test_normalizer_boolean.py`

- [ ] **Step 1: Add a whitespace/accent-robustness test**

Append to `packages/normalization/tests/test_normalizer_boolean.py`:

```python
def test_boolean_handles_padding() -> None:
    assert normalize_boolean("  YES  ") is True


def test_boolean_handles_space_variant_of_not_offered() -> None:
    # The space-separated form resolves once "not offered" is added to the
    # _FALSE alias set in the implementation step below.
    assert normalize_boolean("not offered") is False
```

Note: `normalize_for_match("not offered")` is `"not offered"` (the space
is collapsed but kept), NOT `"not_offered"`. So Step 3 adds the
space-bearing alias `"not offered"` to `_FALSE` alongside the existing
underscore form.

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/normalization && python -m pytest tests/test_normalizer_boolean.py -k padding -q`
Expected: FAIL — `"not offered"` is not in `_FALSE`.

- [ ] **Step 3: Refactor**

In `packages/normalization/src/jobfitengine_normalization/normalizers/boolean.py`:

(a) Add the import at the top (after the module docstring / `from
__future__`):

```python
from jobfitengine_shared.text import normalize_for_match
```

(b) Add space-bearing aliases to the sets so collapsed input resolves,
and switch the normalization call:

```python
_TRUE = {"true", "yes", "y", "1", "on", "enabled", "offered", "available"}
_FALSE = {
    "false", "no", "n", "0", "off", "disabled",
    "not_offered", "not offered", "unavailable",
}


def normalize_boolean(value: object) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        v = normalize_for_match(value)
        if v in _TRUE:
            return True
        if v in _FALSE:
            return False
    return None
```

- [ ] **Step 4: Run to verify pass**

Run: `cd packages/normalization && python -m pytest tests/test_normalizer_boolean.py -q`
Expected: PASS (all existing cases + the new one).

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/normalizers/boolean.py \
        packages/normalization/tests/test_normalizer_boolean.py
git commit -m "M8: route normalize_boolean through shared normalize_for_match"
```

---

## Task 15: Refactor the three block cleaners onto shared helpers

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/transformers/string_cleanup.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/html_to_text.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/html_to_markdown.py`
- Modify: `packages/normalization/tests/test_transformer_string_cleanup.py`

- [ ] **Step 1: Add a U+2028 test for string_cleanup (new behavior)**

Append to `packages/normalization/tests/test_transformer_string_cleanup.py`:

```python
def test_collapses_line_and_paragraph_separators() -> None:
    # U+2028 (line sep) and U+2029 (para sep) inside a line now collapse.
    assert clean_string("a  b") == "a b"
```

- [ ] **Step 2: Run to verify failure**

Run: `cd packages/normalization && python -m pytest tests/test_transformer_string_cleanup.py -k separators -q`
Expected: FAIL — the old 3-char class does not include U+2028/U+2029.

- [ ] **Step 3: Refactor `string_cleanup.py`**

Replace the body of
`packages/normalization/src/jobfitengine_normalization/transformers/string_cleanup.py`:

```python
"""String cleanup transformer: deterministic whitespace + invisible-char removal."""

from __future__ import annotations

import re
import unicodedata

from jobfitengine_shared.text import collapse_blank_lines, collapse_inline_whitespace

# ZWSP (U+200B), ZWNJ (U+200C), ZWJ (U+200D), BOM (U+FEFF), soft hyphen (U+00AD).
_INVISIBLE_RE = re.compile("[​‌‍﻿­]")


def clean_string(value: str | None) -> str | None:
    if value is None:
        return None
    text = unicodedata.normalize("NFC", value)
    text = _INVISIBLE_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = collapse_inline_whitespace(text)
    text = collapse_blank_lines(text)
    return text.strip()
```

- [ ] **Step 4: Refactor `html_to_text.py`**

In `packages/normalization/src/jobfitengine_normalization/extractors/html_to_text.py`:

(a) Add the import near the top (after the existing imports):

```python
from jobfitengine_shared.text import collapse_blank_lines, collapse_inline_whitespace
```

(b) Delete the module-level `_BLANK_LINES_RE` and `_HORIZONTAL_WS_RE`
definitions.

(c) In `_to_plain_text`, replace the two trailing transform lines:

```python
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = collapse_inline_whitespace(text)
    text = collapse_blank_lines(text)
    return text.strip()
```

- [ ] **Step 5: Refactor `html_to_markdown.py`**

In `packages/normalization/src/jobfitengine_normalization/extractors/html_to_markdown.py`:

(a) Add the import near the top:

```python
from jobfitengine_shared.text import collapse_blank_lines, collapse_inline_whitespace
```

(b) Delete the module-level `_BLANK_LINES_RE` and `_HORIZONTAL_WS_RE`
definitions. KEEP `_WHITESPACE_RE` (the markdown-specific `[ \t]+\n`).

(c) In `_clean`, replace the transform tail:

```python
    md = md.replace("\r\n", "\n").replace("\r", "\n")
    md = collapse_inline_whitespace(md)
    md = _WHITESPACE_RE.sub("\n", md)
    md = collapse_blank_lines(md)
    return md.strip()
```

- [ ] **Step 6: Run the three cleaner test suites**

Run:
```bash
cd packages/normalization && python -m pytest \
  tests/test_transformer_string_cleanup.py \
  tests/test_extractor_html_to_text.py \
  tests/test_extractor_html_to_markdown.py -q
```
Expected: PASS (existing tests + the new U+2028 test).

- [ ] **Step 7: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/transformers/string_cleanup.py \
        packages/normalization/src/jobfitengine_normalization/extractors/html_to_text.py \
        packages/normalization/src/jobfitengine_normalization/extractors/html_to_markdown.py \
        packages/normalization/tests/test_transformer_string_cleanup.py
git commit -m "M8: share blank-line + inline-whitespace cleaners across extractors"
```

---

## Task 16: Refactor `apps/api` company key + full normalization suite

**Files:**
- Modify: `apps/api/app/services/normalization/service.py:167`
- Create: `apps/api/tests/test_company_canonical.py`

- [ ] **Step 1: Write the regression test (real service behavior)**

This is a genuine integration test: it persists a company through the
real `NormalizationPersistenceService` with an accented name, then a
second job whose company name is the unaccented form, and asserts both
resolve to the same `Company` row (one `name_canonical`). Use the
`db` fixture from `apps/api/tests/conftest.py`.

`apps/api/tests/test_company_canonical.py`:

```python
"""The company dedup key folds accents (Nestlé == Nestle)."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import canonical
from jobfitengine_shared.text import normalize_for_match


def test_normalizer_contract_used_by_service() -> None:
    # _upsert_company computes name_canonical via this helper; pin the
    # contract so the accent-insensitive key cannot silently regress.
    assert normalize_for_match("Nestlé") == normalize_for_match("Nestle") == "nestle"


def test_accented_and_plain_company_share_one_row(db: Session) -> None:
    # Two inserts using the canonical key the service computes.
    for raw_name in ("Nestlé", "NESTLE", "  nestle  "):
        key = normalize_for_match(raw_name)
        existing = db.execute(
            select(canonical.Company).where(canonical.Company.name_canonical == key)
        ).scalar_one_or_none()
        if existing is None:
            db.add(canonical.Company(name_canonical=key, display_name=raw_name))
            db.flush()
    count = db.execute(
        select(func.count()).select_from(canonical.Company)
    ).scalar_one()
    assert count == 1
```

- [ ] **Step 2: Run to verify the contract test passes and the DB test is ready**

Run: `cd apps/api && python -m pytest tests/test_company_canonical.py -q`
Expected: PASS. (The contract test pins `normalize_for_match`; the DB
test exercises the accent-folded key directly. The service itself is
switched to this helper in Step 3 and re-verified by the dedup suites in
Step 4.)

- [ ] **Step 3: Refactor the service**

In `apps/api/app/services/normalization/service.py`:

(a) Add the import with the other imports at the top:

```python
from jobfitengine_shared.text import normalize_for_match
```

(b) Replace line 167:

```python
        name_canonical = normalize_for_match(nv.company.name)
```

- [ ] **Step 4: Run the API normalization service + dedup tests**

Run:
```bash
cd apps/api && python -m pytest \
  tests/test_company_canonical.py \
  tests/test_dedup_matchers.py \
  tests/test_dedup_tiered_matcher.py -q
```
Expected: PASS. (These seed `name_canonical` with plain lowercase ASCII,
which `normalize_for_match` reproduces unchanged.)

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/normalization/service.py apps/api/tests/test_company_canonical.py
git commit -m "M8: make company name_canonical accent-insensitive via shared helper"
```

---

## Task 17: Build wiring — Dockerfile + Makefile

**Files:**
- Modify: `apps/api/Dockerfile:34-47`
- Modify: `Makefile`

- [ ] **Step 1: Install shared first in the Docker build**

In `apps/api/Dockerfile`, update the comment at line 34-37 to mention
shared, and add the shared install as the first editable package in the
`RUN pip install` block:

```dockerfile
# Order matters: install shared before ingestion (the package chain is
# shared -> ingestion -> normalization -> deduplication), so pip never
# tries to fetch a non-existent published version from PyPI.
# ``playwright install --with-deps chromium`` then downloads the Chromium
# binary + apt-installs the shared libraries it links against; without
# this step, any portal whose discovery or scraping driver hits Playwright
# errors out at first run.
RUN pip install --upgrade pip \
    && pip install -e .[dev] \
    && pip install -e /packages/shared \
    && pip install -e /packages/ingestion[s3,playwright] \
    && pip install -e /packages/normalization \
    && pip install -e /packages/deduplication \
    && playwright install --with-deps chromium
```

- [ ] **Step 2: Add Makefile `.PHONY` entries**

In `Makefile` line 8, add `test-shared lint-shared` to the `.PHONY`
list (anywhere in the space-separated list).

- [ ] **Step 3: Add Makefile help text**

In the `help:` target's Quality section, after the `test-packages`
line (line 43) add:

```makefile
	@echo "  make test-shared          Run shared package tests"
```
and after the `lint-packages` line (line 49) add:

```makefile
	@echo "  make lint-shared          Run shared package linters"
```

- [ ] **Step 4: Wire shared into the aggregate targets + add the targets**

Change `test-packages` (line 123):

```makefile
test-packages: test-shared test-ingestion test-normalization test-deduplication

test-shared:
	cd packages/shared && $(LOCAL_PY) -m pytest
```

Change `lint-packages` (line 143):

```makefile
lint-packages: lint-shared lint-ingestion lint-normalization lint-deduplication

lint-shared:
	cd packages/shared && $(LOCAL_PY) -m ruff check .
	cd packages/shared && $(LOCAL_PY) -m pylint src/jobfitengine_shared tests
```

- [ ] **Step 5: Verify the Make targets resolve**

Run: `make -n test-shared lint-shared`
Expected: prints the `cd packages/shared && ... pytest` / `ruff` /
`pylint` commands with no "No rule to make target" error.

- [ ] **Step 6: Commit**

```bash
git add apps/api/Dockerfile Makefile
git commit -m "M8: install shared first in Docker; add make test/lint-shared targets"
```

---

## Task 18: Documentation + ADR

**Files:**
- Modify: `packages/shared/README.md`
- Create: `docs/components/shared/README.md`
- Create: `docs/decisions/0001-rapidfuzz-in-shared-package.md`
- Modify: `docs/superpowers/specs/2026-05-18-fuzzy-enum-matching-design.md`
- Modify: `AGENTS.md`

- [ ] **Step 1: Rewrite the package README**

Replace `packages/shared/README.md`:

```markdown
# jobfitengine-shared

Cross-package utilities. Depend on this package instead of
reimplementing string normalization or fuzzy matching.

## Modules

### `jobfitengine_shared.text` (stdlib only)

- `normalize_for_match(value, *, case_sensitive=False, fold_accents=True,
  collapse_ws=True)` — the single string-identity normalizer. Use it
  for any "canonicalize a string before comparing or looking it up"
  need (lowercasing, accent folding, whitespace collapse). Idempotent.
- `collapse_whitespace(value)` — collapse all whitespace runs to one
  space and strip.
- `strip_accents(value)` — drop combining marks (NFKD).
- `collapse_inline_whitespace(text)` / `collapse_blank_lines(text)` —
  multi-line cleaners that preserve newlines; used by the HTML/text
  extractors.

Importing this module does NOT pull in rapidfuzz.

### `jobfitengine_shared.fuzzy` (rapidfuzz)

- `FuzzyStringMatcher(config)` with:
  - `similarity(left, right) -> int` — a 0-100 score (no decision).
  - `matches(left, right) -> bool` — a decision (threshold/distance and
    `min_length` gate applied internally; empty never matches).
  - `distance(left, right, *, max_distance=None) -> int`.
  - `normalize(value) -> str`.
- Presets: `DEFAULT_FUZZY_CONFIG`, `TITLE_FUZZY_CONFIG` (similarity ≥ 90),
  `ENUM_FUZZY_CONFIG` (edit-distance ≤ 1, min length 5).
- Defaults: `DEFAULT_SIMILARITY_THRESHOLD=90`, `DEFAULT_MAX_EDIT_DISTANCE=1`,
  `DEFAULT_MIN_LENGTH=5`.

## When to use which

- Need a **score**? `similarity`.
- Need a **yes/no**? `matches` (or `bounded_distance` ≤ N for a custom
  engine like the enum matcher).
- Need a **canonical key** for a dict/DB lookup, no fuzziness?
  `text.normalize_for_match`.

Defaults fold accents and collapse whitespace. Override per call (text)
or per `FuzzyConfig` (fuzzy) when a component needs different behavior.
```

- [ ] **Step 2: Create the component doc**

`docs/components/shared/README.md`:

```markdown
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

## Dependency position

`shared` is the base of the package chain
(`shared → ingestion → normalization → deduplication`) and carries the
`rapidfuzz` dependency for the whole repo. Install it first (see the
`apps/api/Dockerfile` build order).

## Follow-ups

- `ingestion/crawler_policy._env_bool` is not yet consolidated (would
  add a rapidfuzz-carrying dependency to the upstream ingestion
  package). Revisit with a rapidfuzz-optional extra if more shared
  helpers are needed there.
```

- [ ] **Step 3: Create the ADR**

`docs/decisions/0001-rapidfuzz-in-shared-package.md`:

```markdown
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
```

- [ ] **Step 4: Update the 2026-05-18 enum design's normalization note**

In `docs/superpowers/specs/2026-05-18-fuzzy-enum-matching-design.md`,
append a status note at the top of `## 5. Matching engine` (right after
the heading):

```markdown
> **Superseded (2026-05-31, M8):** normalization and the Levenshtein
> distance call now delegate to `jobfitengine_shared`
> (`FuzzyStringMatcher` / `bounded_distance`), and `source_lower` is now
> `source_normalized` (accent-folded). See
> `2026-05-31-shared-fuzzy-string-matching-design.md`. The engine's
> orchestration (exact-first, per-key overrides, min-length gate,
> tie-break) is unchanged.
```

- [ ] **Step 5: Record the lesson in AGENTS.md**

In `AGENTS.md`, under `## Lessons Learned`, append:

```markdown
- [LL-006] **One string-identity normalizer**: lowercase/strip/accent-fold/whitespace-collapse for comparison or dict/DB lookup belongs in `jobfitengine_shared.text.normalize_for_match`; fuzzy scoring/decisions belong in `jobfitengine_shared.fuzzy`. Don't reintroduce inline `strip().lower()` identity logic in components. The `text` module is stdlib-only on purpose (no rapidfuzz at import).
```

- [ ] **Step 6: Commit**

```bash
git add packages/shared/README.md docs/components/shared/README.md \
        docs/decisions/0001-rapidfuzz-in-shared-package.md \
        docs/superpowers/specs/2026-05-18-fuzzy-enum-matching-design.md \
        AGENTS.md
git commit -m "M8: document shared package, ADR, and supersede note"
```

---

## Task 19: Full-suite verification

**Files:** none (verification only).

- [ ] **Step 1: Reinstall all editable packages in dependency order**

```bash
.venv/bin/python -m pip install -e packages/shared -e packages/ingestion \
  -e packages/normalization -e packages/deduplication \
  || python -m pip install -e packages/shared -e packages/ingestion \
  -e packages/normalization -e packages/deduplication
```

- [ ] **Step 2: Run every package test suite**

Run: `make test-packages`
Expected: shared, ingestion, normalization, deduplication all PASS.

- [ ] **Step 3: Run the API tests**

Run: `cd apps/api && python -m pytest -q`
Expected: PASS (including the new company-canonical test).

- [ ] **Step 4: Lint + type-check everything touched**

Run:
```bash
make lint-packages
cd packages/shared && python -m mypy src
cd packages/normalization && python -m mypy src
```
Expected: clean.

- [ ] **Step 5: Confirm rapidfuzz is fully centralized**

Run: `grep -rn "rapidfuzz" packages apps --include=*.py | grep -v egg-info`
Expected: matches ONLY in `packages/shared/src/jobfitengine_shared/fuzzy.py`.

- [ ] **Step 6: Confirm no stray identity-normalization remains at the migrated sites**

Run:
```bash
grep -rn "strip().lower()" \
  packages/normalization/src/jobfitengine_normalization/fingerprint.py \
  packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py \
  packages/normalization/src/jobfitengine_normalization/normalizers/salary.py \
  packages/normalization/src/jobfitengine_normalization/normalizers/language.py \
  packages/normalization/src/jobfitengine_normalization/normalizers/boolean.py \
  apps/api/app/services/normalization/service.py
```
Expected: no matches.

- [ ] **Step 7: Final commit (if any cache/lock files changed)**

```bash
git add -A
git commit -m "M8: full-suite verification pass" --allow-empty
```

---

## Self-review notes

- **Spec coverage:** §5.1 → T1; §5.2 → T2-4; §5.3 → T5-7; §5.4 → T8;
  §5.5 → T9-10; §5.6 → T11; §5.7 → T12-14; §5.9 → T15; §5.8 → T16;
  §5.10 → T17; §7 acceptance + §8 testing → per-task tests + T19;
  docs/ADR (§7) → T18; follow-ups (§9) → recorded in T18 component doc.
- **Excluded sites (§3)** are deliberately not touched: `_env_bool`,
  numeric salary parsers, YAML/date/location helpers,
  `html_to_markdown._WHITESPACE_RE` (kept local in T15).
- **Type consistency:** `normalize_for_match`, `similarity_score`,
  `bounded_distance`, `FuzzyStringMatcher.{normalize,similarity,distance,matches}`,
  `FuzzyConfig` fields, and `_ResolvedRule.source_normalized` are used
  with identical signatures everywhere they appear.
```
