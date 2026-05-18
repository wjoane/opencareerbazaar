# Recursive & Iterative Extraction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend `packages/normalization` so per-portal YAML configs can chain extraction steps via `extracted.<field>` paths and iterate through ordered fallback strategies that fall through on miss, blank, or error.

**Architecture:** Add a mutable `extracted: dict[str, Any]` slot to `ExtractorContext` populated by the pipeline as each field completes. Introduce a single `_resolve_path(path, ctx)` helper in `extractors/base.py` that dispatches `extracted.<...>` prefixes to a dot-walker over `ctx.extracted` and otherwise delegates to the existing ingestion path resolver. Refactor `NormalizationPipeline._try_strategies` to fall through on miss / blank / error outcomes and record every attempt in `extraction_metadata.<field>.attempts`. Add a new `HtmlToTextExtractor` mirroring `HtmlToMarkdownExtractor` so configs can derive `description_plain` from `extracted.description_html`.

**Tech Stack:** Python 3.12 · pytest · Pydantic v2 · BeautifulSoup4 · bleach · pure-Python dataclasses.

**Spec:** [`docs/superpowers/specs/2026-05-17-recursive-iterative-extraction-design.md`](../specs/2026-05-17-recursive-iterative-extraction-design.md)

---

## File Map

**Modify:**
- `packages/normalization/src/jobfitengine_normalization/extractors/base.py` — add `extracted` field to `ExtractorContext`; add `_resolve_path` helper.
- `packages/normalization/src/jobfitengine_normalization/extractors/jsonpath.py` — switch path read to `_resolve_path`.
- `packages/normalization/src/jobfitengine_normalization/extractors/regex.py` — switch path read to `_resolve_path`.
- `packages/normalization/src/jobfitengine_normalization/extractors/html_to_markdown.py` — switch path read to `_resolve_path`.
- `packages/normalization/src/jobfitengine_normalization/extractors/css_selector.py` — switch path read to `_resolve_path`.
- `packages/normalization/src/jobfitengine_normalization/extractors/enum_mapping.py` — switch path read to `_resolve_path`.
- `packages/normalization/src/jobfitengine_normalization/extractors/heuristic.py` — switch path read to `_resolve_path`.
- `packages/normalization/src/jobfitengine_normalization/extractors/__init__.py` — re-export `HtmlToTextExtractor`.
- `packages/normalization/src/jobfitengine_normalization/enums.py` — add `HTML_TO_TEXT = "html_to_text"`.
- `packages/normalization/src/jobfitengine_normalization/pipeline.py` — register new extractor; refactor `_try_strategies`; populate `ctx.extracted`; add `attempts` to meta.
- `docs/components/normalization/README.md` — document `extracted.*` paths, iterative semantics, add `html_to_text` row to strategies table.
- `config/portals.example.yml` — add one commented example using `extracted.*`.
- `docs/superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md` — add forward-pointer to the M2.1 spec.

**Create:**
- `packages/normalization/src/jobfitengine_normalization/extractors/html_to_text.py` — new `HtmlToTextExtractor`.
- `packages/normalization/tests/test_extractor_base.py` — unit tests for `_resolve_path`.
- `packages/normalization/tests/test_extractor_html_to_text.py` — unit tests for `HtmlToTextExtractor`.
- `packages/normalization/tests/test_pipeline_recursive_extraction.py` — end-to-end recursive chain test.
- `packages/normalization/tests/test_pipeline_iterative_fallback.py` — fall-through on miss / blank / error tests.
- `packages/normalization/tests/test_pipeline_forward_reference.py` — forward-ref handling test.

**Run after every commit:**

```bash
make test-normalization
```

---

## Task 1: Add `extracted` slot to `ExtractorContext`

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/base.py`
- Test: `packages/normalization/tests/test_extractor_base.py` *(new)*

- [ ] **Step 1: Write the failing test**

Create `packages/normalization/tests/test_extractor_base.py`:

```python
from __future__ import annotations

from jobfitengine_normalization.extractors.base import ExtractorContext


def test_extractor_context_extracted_defaults_to_empty_dict() -> None:
    ctx = ExtractorContext(raw={}, envelope={"raw": {}})
    assert ctx.extracted == {}


def test_extractor_context_extracted_is_mutable() -> None:
    ctx = ExtractorContext(raw={}, envelope={"raw": {}})
    ctx.extracted["foo"] = "bar"
    assert ctx.extracted == {"foo": "bar"}


def test_extractor_context_extracted_accepts_initial_value() -> None:
    ctx = ExtractorContext(
        raw={}, envelope={"raw": {}}, extracted={"title": "Senior Engineer"},
    )
    assert ctx.extracted["title"] == "Senior Engineer"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/normalization && python -m pytest tests/test_extractor_base.py -v`
Expected: FAIL on `TypeError` or `AttributeError` — `ExtractorContext` has no `extracted` argument / attribute.

- [ ] **Step 3: Modify `ExtractorContext` to add the new slot**

Replace the dataclass definition in `packages/normalization/src/jobfitengine_normalization/extractors/base.py`:

```python
"""Protocols + value types shared by every extractor strategy.

Extractors are pure functions of (raw envelope, source-trace, strategy config).
They return ``ExtractionResult`` carrying the raw value, the strategy
identifier, and the source-path string for provenance. Normalization,
validation, and persistence are downstream concerns.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from ..config import FieldStrategy


@dataclass(slots=True)
class ExtractorContext:
    raw: dict[str, Any]
    envelope: dict[str, Any]
    extracted: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    found: bool
    raw_value: Any = None
    source_path: str | None = None
    strategy: str = ""
    error: str | None = None


class ExtractorStrategy(Protocol):
    """Interface every concrete extractor implements."""

    name: str

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult: ...
```

Note: `frozen=True` is dropped from `ExtractorContext` so the `extracted` dict can grow as the pipeline walks fields. `slots=True` and the freeze on `ExtractionResult` stay.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd packages/normalization && python -m pytest tests/test_extractor_base.py -v`
Expected: PASS (all three tests).

- [ ] **Step 5: Run the existing test suite to confirm no regression**

Run: `make test-normalization`
Expected: All existing tests still pass. Existing `_ctx()` helpers in test files construct `ExtractorContext(raw=..., envelope=...)` — the new field has a default and is backward compatible.

- [ ] **Step 6: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/base.py \
        packages/normalization/tests/test_extractor_base.py
git commit -m "$(cat <<'EOF'
Normalization (M2.1): add `extracted` slot to ExtractorContext.

Mutable dict that the pipeline will populate as each field completes,
so later-extracted fields can read it via `extracted.<field>` paths.
Drops `frozen=True` so the dict can grow during a pipeline run; slots
and the ExtractionResult freeze are unchanged.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 2: Add `_resolve_path` helper

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/base.py`
- Test: `packages/normalization/tests/test_extractor_base.py`

- [ ] **Step 1: Write the failing test**

Append to `packages/normalization/tests/test_extractor_base.py`:

```python
from jobfitengine_normalization.extractors.base import _resolve_path


def test_resolve_path_envelope_passthrough() -> None:
    ctx = ExtractorContext(raw={"title": "Eng"}, envelope={"raw": {"title": "Eng"}})
    assert _resolve_path("raw.title", ctx) == "Eng"


def test_resolve_path_extracted_simple() -> None:
    ctx = ExtractorContext(
        raw={}, envelope={"raw": {}}, extracted={"description_plain": "hello"},
    )
    assert _resolve_path("extracted.description_plain", ctx) == "hello"


def test_resolve_path_extracted_nested() -> None:
    ctx = ExtractorContext(
        raw={}, envelope={"raw": {}},
        extracted={"salary_ashby": {"currency": "EUR"}},
    )
    assert _resolve_path("extracted.salary_ashby.currency", ctx) == "EUR"


def test_resolve_path_extracted_missing_returns_none() -> None:
    ctx = ExtractorContext(raw={}, envelope={"raw": {}}, extracted={})
    assert _resolve_path("extracted.nope", ctx) is None


def test_resolve_path_extracted_missing_nested_returns_none() -> None:
    ctx = ExtractorContext(
        raw={}, envelope={"raw": {}},
        extracted={"salary_ashby": {"currency": "EUR"}},
    )
    assert _resolve_path("extracted.salary_ashby.period", ctx) is None


def test_resolve_path_extracted_empty_suffix_returns_none() -> None:
    ctx = ExtractorContext(raw={}, envelope={"raw": {}}, extracted={"x": 1})
    assert _resolve_path("extracted.", ctx) is None


def test_resolve_path_extracted_traverses_through_non_dict_returns_none() -> None:
    ctx = ExtractorContext(
        raw={}, envelope={"raw": {}}, extracted={"x": "not-a-dict"},
    )
    assert _resolve_path("extracted.x.y", ctx) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/normalization && python -m pytest tests/test_extractor_base.py -v -k "resolve_path"`
Expected: FAIL on `ImportError` — `_resolve_path` does not exist.

- [ ] **Step 3: Add the helper**

Append to `packages/normalization/src/jobfitengine_normalization/extractors/base.py`:

```python
from jobfitengine_ingestion.mapping import extract as _ingestion_extract


def _resolve_path(path: str, ctx: ExtractorContext) -> Any:
    """Resolve a dotted path against either the envelope or already-extracted fields.

    Paths starting with ``"extracted."`` walk through ``ctx.extracted``;
    every other path delegates to the ingestion package's restricted
    dot-path resolver against the envelope. Missing keys, empty suffixes,
    and traversal through non-dicts all return ``None`` so each extractor
    can apply its own type-check / error-message conventions.
    """
    if path.startswith("extracted."):
        rest = path[len("extracted."):]
        if not rest:
            return None
        node: Any = ctx.extracted
        for segment in rest.split("."):
            if not isinstance(node, dict) or segment not in node:
                return None
            node = node[segment]
        return node
    return _ingestion_extract(ctx.envelope, path)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd packages/normalization && python -m pytest tests/test_extractor_base.py -v`
Expected: PASS (all `_resolve_path` tests).

- [ ] **Step 5: Run the existing test suite to confirm no regression**

Run: `make test-normalization`
Expected: All tests pass. No existing code calls `_resolve_path` yet.

- [ ] **Step 6: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/base.py \
        packages/normalization/tests/test_extractor_base.py
git commit -m "$(cat <<'EOF'
Normalization (M2.1): add _resolve_path helper for extracted.* paths.

Dispatches `extracted.<...>` prefixes to a dot-walker over
ctx.extracted; everything else delegates to the ingestion package's
existing restricted resolver against the envelope. Returns None for
missing keys so each extractor can apply its own type-check.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 3: Switch all extractors to use `_resolve_path`

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/jsonpath.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/regex.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/html_to_markdown.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/css_selector.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/enum_mapping.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/heuristic.py`

This is a pure refactor — semantics are unchanged for paths not starting with `extracted.`. Existing tests must keep passing without modification.

- [ ] **Step 1: Update `jsonpath.py`**

In `packages/normalization/src/jobfitengine_normalization/extractors/jsonpath.py`, replace:

```python
from jobfitengine_ingestion.mapping import extract as _extract_path
```

with:

```python
from .base import _resolve_path
```

And change the call inside `extract()`:

```python
value: Any = _extract_path(ctx.envelope, spec.path)
```

to:

```python
value: Any = _resolve_path(spec.path, ctx)
```

- [ ] **Step 2: Update `regex.py`**

Same import swap in `packages/normalization/src/jobfitengine_normalization/extractors/regex.py`:

Replace `from jobfitengine_ingestion.mapping import extract as _extract_path` with `from .base import _resolve_path`.

Change `haystack = _extract_path(ctx.envelope, spec.path)` to `haystack = _resolve_path(spec.path, ctx)`.

- [ ] **Step 3: Update `html_to_markdown.py`**

Same swap in `packages/normalization/src/jobfitengine_normalization/extractors/html_to_markdown.py`:

Replace `from jobfitengine_ingestion.mapping import extract as _extract_path` with `from .base import _resolve_path`.

Change `html = _extract_path(ctx.envelope, spec.path)` to `html = _resolve_path(spec.path, ctx)`.

- [ ] **Step 4: Update `css_selector.py`**

Same swap in `packages/normalization/src/jobfitengine_normalization/extractors/css_selector.py`:

Replace `from jobfitengine_ingestion.mapping import extract as _extract_path` with `from .base import _resolve_path`.

Change `html = _extract_path(ctx.envelope, spec.path)` to `html = _resolve_path(spec.path, ctx)`.

- [ ] **Step 5: Update `enum_mapping.py`**

Same swap in `packages/normalization/src/jobfitengine_normalization/extractors/enum_mapping.py`:

Replace `from jobfitengine_ingestion.mapping import extract as _extract_path` with `from .base import _resolve_path`.

Change `raw = _extract_path(ctx.envelope, spec.path)` to `raw = _resolve_path(spec.path, ctx)`.

- [ ] **Step 6: Update `heuristic.py`**

Same swap in `packages/normalization/src/jobfitengine_normalization/extractors/heuristic.py`:

Replace `from jobfitengine_ingestion.mapping import extract as _extract_path` with `from .base import _resolve_path`.

Change `haystack = _extract_path(ctx.envelope, spec.path)` to `haystack = _resolve_path(spec.path, ctx)`.

- [ ] **Step 7: Run the full normalization test suite**

Run: `make test-normalization`
Expected: All existing tests pass. The seven `test_extractor_*.py` files exercise the envelope-path branch only, so the refactor is transparent to them.

- [ ] **Step 8: Add a recursive-path test using one extractor (proves the wiring)**

Append to `packages/normalization/tests/test_extractor_base.py`:

```python
from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors.regex import RegexExtractor


def test_regex_reads_from_extracted_field() -> None:
    ctx = ExtractorContext(
        raw={}, envelope={"raw": {}},
        extracted={"description_plain": "salary: $45000 per year"},
    )
    res = RegexExtractor().extract(
        FieldStrategy(strategy="regex",
                      path="extracted.description_plain",
                      pattern=r"salary[:\s]+\$?([0-9,]+)"),
        ctx,
    )
    assert res.found
    assert res.raw_value == "45000"
    assert "extracted.description_plain" in res.source_path
```

Run: `cd packages/normalization && python -m pytest tests/test_extractor_base.py::test_regex_reads_from_extracted_field -v`
Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/jsonpath.py \
        packages/normalization/src/jobfitengine_normalization/extractors/regex.py \
        packages/normalization/src/jobfitengine_normalization/extractors/html_to_markdown.py \
        packages/normalization/src/jobfitengine_normalization/extractors/css_selector.py \
        packages/normalization/src/jobfitengine_normalization/extractors/enum_mapping.py \
        packages/normalization/src/jobfitengine_normalization/extractors/heuristic.py \
        packages/normalization/tests/test_extractor_base.py
git commit -m "$(cat <<'EOF'
Normalization (M2.1): route every extractor's path read through _resolve_path.

Pure refactor: paths starting with raw. / envelope. still delegate to
the ingestion package's resolver, but extractors now also accept
extracted.<field>[.subpath] paths. Adds a regression test proving the
RegexExtractor can read from ctx.extracted.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 4: Add `HTML_TO_TEXT` enum entry

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/enums.py`
- Test: `packages/normalization/tests/test_enums.py`

- [ ] **Step 1: Write the failing test**

Look at `packages/normalization/tests/test_enums.py` to match the existing assertion style, then append:

```python
def test_html_to_text_strategy_present() -> None:
    from jobfitengine_normalization.enums import ExtractionStrategy

    assert ExtractionStrategy.HTML_TO_TEXT.value == "html_to_text"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/normalization && python -m pytest tests/test_enums.py::test_html_to_text_strategy_present -v`
Expected: FAIL on `AttributeError: HTML_TO_TEXT`.

- [ ] **Step 3: Add the enum entry**

In `packages/normalization/src/jobfitengine_normalization/enums.py`, modify the `ExtractionStrategy` block (around line 133):

```python
class ExtractionStrategy(StrEnum):
    JSONPATH = "jsonpath"
    JMESPATH = "jmespath"
    HTML_TO_MARKDOWN = "html_to_markdown"
    HTML_TO_TEXT = "html_to_text"
    REGEX = "regex"
    CSS_SELECTOR = "css_selector"
    XPATH = "xpath"
    ENUM_MAPPING = "enum_mapping"
    HEURISTIC = "heuristic"
    LLM = "llm"
    LITERAL = "literal"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd packages/normalization && python -m pytest tests/test_enums.py -v`
Expected: PASS.

- [ ] **Step 5: Confirm config validation accepts the new strategy**

Run: `cd packages/normalization && python -m pytest tests/test_config.py -v`
Expected: PASS. The `FieldStrategy._strategy_known` validator (in `config.py`) checks membership in `ExtractionStrategy`, so no further config-side change is needed.

- [ ] **Step 6: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/enums.py \
        packages/normalization/tests/test_enums.py
git commit -m "$(cat <<'EOF'
Normalization (M2.1): add HTML_TO_TEXT to ExtractionStrategy enum.

Unlocks config validation for the new html_to_text strategy. Extractor
implementation follows in the next commit.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 5: Implement `HtmlToTextExtractor`

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/html_to_text.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/__init__.py`
- Test: `packages/normalization/tests/test_extractor_html_to_text.py` *(new)*

- [ ] **Step 1: Write the failing tests**

Create `packages/normalization/tests/test_extractor_html_to_text.py`:

```python
from __future__ import annotations

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.html_to_text import HtmlToTextExtractor


def _ctx(raw: dict | None = None, extracted: dict | None = None) -> ExtractorContext:
    return ExtractorContext(
        raw=raw or {}, envelope={"raw": raw or {}}, extracted=extracted or {},
    )


def test_converts_basic_html_to_plain_text() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="raw.description_html"),
        _ctx({"description_html": "<h3>About</h3><ul><li>fast</li><li>fun</li></ul>"}),
    )
    assert res.found
    assert "About" in res.raw_value
    assert "fast" in res.raw_value
    assert "fun" in res.raw_value
    assert "<" not in res.raw_value
    assert ">" not in res.raw_value


def test_strips_script_and_style_contents() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="raw.description_html"),
        _ctx({"description_html":
              "<p>safe</p><script>alert(1)</script><style>p{color:red}</style>"}),
    )
    assert res.found
    assert "safe" in res.raw_value
    assert "alert" not in res.raw_value
    assert "color" not in res.raw_value


def test_collapses_whitespace() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="raw.description_html"),
        _ctx({"description_html": "<p>hello&nbsp;world</p>\n\n\n<p>  extra  </p>"}),
    )
    assert res.found
    assert "hello world" in res.raw_value
    assert "\n\n\n" not in res.raw_value
    assert "  " not in res.raw_value


def test_returns_not_found_when_path_missing() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="raw.missing"),
        _ctx({}),
    )
    assert not res.found


def test_returns_not_found_when_value_is_not_a_string() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="raw.description_html"),
        _ctx({"description_html": ["not", "a", "string"]}),
    )
    assert not res.found


def test_requires_path() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path=None),
        _ctx({}),
    )
    assert not res.found
    assert res.error and "path" in res.error.lower()


def test_reads_from_extracted_field() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="extracted.description_html"),
        _ctx(extracted={"description_html": "<p>derived</p>"}),
    )
    assert res.found
    assert "derived" in res.raw_value
    assert res.source_path and "extracted.description_html" in res.source_path
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/normalization && python -m pytest tests/test_extractor_html_to_text.py -v`
Expected: FAIL with `ModuleNotFoundError: ... html_to_text`.

- [ ] **Step 3: Implement `HtmlToTextExtractor`**

Create `packages/normalization/src/jobfitengine_normalization/extractors/html_to_text.py`:

```python
"""HTML -> plain text extractor.

Sanitizes the HTML first (drops <script>/<style>/<iframe>/<object>/
<embed>/<noscript>, strips event handlers via bleach), then extracts
visible text via BeautifulSoup and collapses whitespace. Output is
intended for the ``description_plain`` column when a portal exposes
only an HTML body.

Mirrors the structure of HtmlToMarkdownExtractor; the only difference
is the final conversion step.
"""

from __future__ import annotations

import re

import bleach
from bs4 import BeautifulSoup

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext, _resolve_path

_ALLOWED_TAGS = [
    "p", "br", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6",
    "strong", "em", "b", "i", "u", "code", "pre", "blockquote", "a",
    "table", "thead", "tbody", "tr", "th", "td", "img",
]
_ALLOWED_ATTRS = {"a": ["href", "title"], "img": ["src", "alt", "title"]}
_DROP_TAGS = ("script", "style", "iframe", "object", "embed", "noscript")
_BLANK_LINES_RE = re.compile(r"\n{3,}")
_HORIZONTAL_WS_RE = re.compile(r"[ ​  \t ]+")


def _drop_unsafe_subtrees(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(_DROP_TAGS):
        tag.decompose()
    return str(soup)


def _to_plain_text(html: str) -> str:
    pruned = _drop_unsafe_subtrees(html)
    sanitized = bleach.clean(
        pruned, tags=_ALLOWED_TAGS, attributes=_ALLOWED_ATTRS, strip=True,
    )
    soup = BeautifulSoup(sanitized, "lxml")
    text = soup.get_text(separator=" ", strip=True)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(_HORIZONTAL_WS_RE.sub(" ", line).strip() for line in text.split("\n"))
    text = _BLANK_LINES_RE.sub("\n\n", text)
    return text.strip()


class HtmlToTextExtractor:
    name = "html_to_text"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="html_to_text strategy requires 'path'")
        html = _resolve_path(spec.path, ctx)
        if not isinstance(html, str) or not html.strip():
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)
        return ExtractionResult(
            found=True, raw_value=_to_plain_text(html), strategy=self.name,
            source_path=f"html_to_text:{spec.path}",
        )
```

- [ ] **Step 4: Re-export from the extractors package**

Edit `packages/normalization/src/jobfitengine_normalization/extractors/__init__.py` to match the existing pattern. Current content:

```python
from __future__ import annotations

from .base import ExtractionResult, ExtractorContext, ExtractorStrategy

__all__ = ["ExtractionResult", "ExtractorContext", "ExtractorStrategy"]
```

This file does not re-export concrete extractors (callers import them directly from their modules — see `pipeline.py`). Leave the `__init__.py` as is; the new extractor is reachable at `jobfitengine_normalization.extractors.html_to_text.HtmlToTextExtractor`, matching the pattern of every other extractor.

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd packages/normalization && python -m pytest tests/test_extractor_html_to_text.py -v`
Expected: PASS (all seven tests).

- [ ] **Step 6: Run the full suite**

Run: `make test-normalization`
Expected: All tests pass.

- [ ] **Step 7: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/html_to_text.py \
        packages/normalization/tests/test_extractor_html_to_text.py
git commit -m "$(cat <<'EOF'
Normalization (M2.1): add HtmlToTextExtractor.

Mirrors HtmlToMarkdownExtractor but converts to plain text via
BeautifulSoup.get_text after the same bleach-based sanitization.
Reads paths via _resolve_path so configs can derive description_plain
from extracted.description_html.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 6: Register `html_to_text` in the pipeline

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/pipeline.py`

- [ ] **Step 1: Write the failing test**

Append to `packages/normalization/tests/test_extractor_html_to_text.py`:

```python
def test_pipeline_knows_html_to_text_strategy() -> None:
    from jobfitengine_normalization import NormalizationPipeline

    pipeline = NormalizationPipeline(normalizer_version="0.1.0")
    assert "html_to_text" in pipeline._strategies
    assert pipeline._strategies["html_to_text"].name == "html_to_text"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/normalization && python -m pytest tests/test_extractor_html_to_text.py::test_pipeline_knows_html_to_text_strategy -v`
Expected: FAIL on `AssertionError` — the strategies dict has no `"html_to_text"` entry.

- [ ] **Step 3: Register the extractor**

In `packages/normalization/src/jobfitengine_normalization/pipeline.py`, add the import near the other extractor imports:

```python
from .extractors.html_to_text import HtmlToTextExtractor
```

And add the strategy entry inside `NormalizationPipeline.__init__`'s `_strategies` dict (currently at lines 71–79). Place it after `html_to_markdown` to keep alphabetical-ish grouping:

```python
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

- [ ] **Step 4: Run test to verify it passes**

Run: `cd packages/normalization && python -m pytest tests/test_extractor_html_to_text.py::test_pipeline_knows_html_to_text_strategy -v`
Expected: PASS.

- [ ] **Step 5: Confirm full suite**

Run: `make test-normalization`
Expected: All tests pass.

- [ ] **Step 6: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/pipeline.py \
        packages/normalization/tests/test_extractor_html_to_text.py
git commit -m "$(cat <<'EOF'
Normalization (M2.1): register html_to_text strategy on the pipeline.

So per-portal configs can declare `{strategy: html_to_text, path: ...}`
and have it dispatched alongside the existing extractors.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 7: Add `_classify` and `_is_blank` helpers

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/pipeline.py`
- Test: `packages/normalization/tests/test_pipeline_iterative_fallback.py` *(new)*

- [ ] **Step 1: Write the failing tests**

Create `packages/normalization/tests/test_pipeline_iterative_fallback.py`:

```python
from __future__ import annotations

from jobfitengine_normalization.extractors import ExtractionResult
from jobfitengine_normalization.pipeline import _classify, _is_blank


def test_is_blank_none() -> None:
    assert _is_blank(None) is True


def test_is_blank_empty_string() -> None:
    assert _is_blank("") is True


def test_is_blank_whitespace_only_string() -> None:
    assert _is_blank("   \t\n  ") is True


def test_is_blank_empty_list() -> None:
    assert _is_blank([]) is True


def test_is_blank_empty_dict() -> None:
    assert _is_blank({}) is True


def test_is_blank_empty_tuple() -> None:
    assert _is_blank(()) is True


def test_is_blank_empty_set() -> None:
    assert _is_blank(set()) is True


def test_is_blank_non_empty_string() -> None:
    assert _is_blank("x") is False


def test_is_blank_non_empty_list() -> None:
    assert _is_blank(["a"]) is False


def test_is_blank_zero() -> None:
    assert _is_blank(0) is False  # 0 is a valid extracted value


def test_is_blank_false() -> None:
    assert _is_blank(False) is False  # False is a valid extracted value


def test_classify_ok() -> None:
    res = ExtractionResult(found=True, raw_value="hello", strategy="regex")
    assert _classify(res) == "ok"


def test_classify_miss() -> None:
    res = ExtractionResult(found=False, strategy="regex")
    assert _classify(res) == "miss"


def test_classify_blank_string() -> None:
    res = ExtractionResult(found=True, raw_value="", strategy="jsonpath")
    assert _classify(res) == "blank"


def test_classify_blank_list() -> None:
    res = ExtractionResult(found=True, raw_value=[], strategy="css_selector")
    assert _classify(res) == "blank"


def test_classify_error() -> None:
    res = ExtractionResult(found=False, strategy="regex",
                           error="path did not resolve to a string")
    assert _classify(res) == "error"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/normalization && python -m pytest tests/test_pipeline_iterative_fallback.py -v`
Expected: FAIL on `ImportError` — `_classify` / `_is_blank` do not exist.

- [ ] **Step 3: Add the helpers**

In `packages/normalization/src/jobfitengine_normalization/pipeline.py`, add at module scope (above the `NormalizationPipeline` class, near the other helpers `_jsonable` / `_maybe_remote_policy` / `_shorten` at the bottom):

```python
def _is_blank(v: Any) -> bool:
    """Return True for values that should be treated as a fall-through miss.

    Covers None, whitespace-only strings, and empty collections. Numeric
    falsy values like 0 and False are intentionally NOT blank: they are
    legitimate extracted values for fields like salary_min or
    relocation_offered.
    """
    if v is None:
        return True
    if isinstance(v, str) and not v.strip():
        return True
    if isinstance(v, (list, tuple, dict, set)) and len(v) == 0:
        return True
    return False


def _classify(res: ExtractionResult) -> str:
    """Bucket an ExtractionResult so the iterative loop can decide fall-through.

    Returns one of: "ok", "miss", "blank", "error".
    """
    if res.error and not res.found:
        return "error"
    if not res.found:
        return "miss"
    if _is_blank(res.raw_value):
        return "blank"
    return "ok"
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd packages/normalization && python -m pytest tests/test_pipeline_iterative_fallback.py -v`
Expected: PASS (all 16 tests).

- [ ] **Step 5: Confirm full suite**

Run: `make test-normalization`
Expected: All tests pass.

- [ ] **Step 6: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/pipeline.py \
        packages/normalization/tests/test_pipeline_iterative_fallback.py
git commit -m "$(cat <<'EOF'
Normalization (M2.1): add _classify + _is_blank pipeline helpers.

Buckets extraction results into ok/miss/blank/error so the iterative
loop can fall through on blank values and errors, not just on
found=False. Numeric zero and False stay valid extracted values.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 8: Refactor `_try_strategies` to fall through on blank/error and accumulate attempts

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/pipeline.py`
- Test: `packages/normalization/tests/test_pipeline_iterative_fallback.py`

- [ ] **Step 1: Write the failing tests**

Append to `packages/normalization/tests/test_pipeline_iterative_fallback.py`:

```python
from jobfitengine_normalization import NormalizationPipeline
from jobfitengine_normalization.config import FieldMappingConfig, FieldStrategy


def _envelope(raw: dict) -> dict:
    return {
        "portal_id": "test", "external_id": "x", "canonical_url": "https://e.example",
        "content_hash": "sha256:test", "raw": raw,
    }


def test_fall_through_on_miss() -> None:
    cfg = FieldMappingConfig(fields={
        "title": [
            FieldStrategy(strategy="jsonpath", path="raw.headline"),  # missing -> miss
            FieldStrategy(strategy="jsonpath", path="raw.title"),     # present -> ok
        ],
    })
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"title": "Senior Engineer"}), config=cfg,
    )
    assert nv.title == "Senior Engineer"
    attempts = nv.extraction_metadata["title"]["attempts"]
    assert [a["outcome"] for a in attempts] == ["miss", "ok"]
    assert nv.extraction_metadata["title"]["strategy"] == "jsonpath"


def test_fall_through_on_blank_string() -> None:
    cfg = FieldMappingConfig(fields={
        "title": [
            FieldStrategy(strategy="jsonpath", path="raw.headline"),  # "" -> blank
            FieldStrategy(strategy="jsonpath", path="raw.title"),     # ok
        ],
    })
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"headline": "   ", "title": "Backend Eng"}),
        config=cfg,
    )
    assert nv.title == "Backend Eng"
    outcomes = [a["outcome"] for a in nv.extraction_metadata["title"]["attempts"]]
    assert outcomes == ["blank", "ok"]


def test_fall_through_on_extractor_error() -> None:
    cfg = FieldMappingConfig(fields={
        "title": [
            FieldStrategy(strategy="regex", path="raw.headline",
                          pattern=r"^(.+)$"),  # path resolves to dict -> error
            FieldStrategy(strategy="jsonpath", path="raw.title"),  # ok
        ],
    })
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"headline": {"nested": "x"}, "title": "Lead Eng"}),
        config=cfg,
    )
    assert nv.title == "Lead Eng"
    outcomes = [a["outcome"] for a in nv.extraction_metadata["title"]["attempts"]]
    assert outcomes == ["error", "ok"]


def test_attempts_recorded_even_when_first_strategy_wins() -> None:
    cfg = FieldMappingConfig(fields={
        "title": [FieldStrategy(strategy="jsonpath", path="raw.title")],
    })
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"title": "T"}), config=cfg,
    )
    attempts = nv.extraction_metadata["title"]["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["outcome"] == "ok"
    assert attempts[0]["strategy"] == "jsonpath"


def test_all_strategies_fail_records_error() -> None:
    cfg = FieldMappingConfig(fields={
        "title": [
            FieldStrategy(strategy="jsonpath", path="raw.headline"),
            FieldStrategy(strategy="jsonpath", path="raw.subject"),
        ],
    })
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({}), config=cfg,
    )
    assert nv.title == "(missing title)"
    assert any(err.field == "title" for err in nv.extraction_errors)
    attempts = nv.extraction_metadata["title"]["attempts"]
    assert [a["outcome"] for a in attempts] == ["miss", "miss"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/normalization && python -m pytest tests/test_pipeline_iterative_fallback.py -v`
Expected: FAIL — `attempts` key not in `extraction_metadata`, and fall-through on blank/error not implemented.

- [ ] **Step 3: Refactor `_try_strategies`**

Replace the body of `_try_strategies` (currently at `pipeline.py:207–229`):

```python
    def _try_strategies(
        self,
        field: str,
        strategies: list[FieldStrategy],
        ctx: ExtractorContext,
        enum_mapping_per_field: dict[str, EnumMappingExtractor],
    ) -> tuple[ExtractionResult, list[dict[str, Any]]]:
        last: ExtractionResult = ExtractionResult(found=False, strategy="(none)")
        attempts: list[dict[str, Any]] = []
        for spec in strategies:
            extractor = (
                enum_mapping_per_field[field]
                if spec.strategy == "enum_mapping" and field in enum_mapping_per_field
                else self._strategies.get(spec.strategy)
            )
            if extractor is None:
                res = ExtractionResult(found=False, strategy=spec.strategy,
                                       error=f"unknown strategy {spec.strategy!r}")
            else:
                res = extractor.extract(spec, ctx)
            outcome = _classify(res)
            attempts.append({
                "strategy": spec.strategy,
                "source_path": res.source_path,
                "outcome": outcome,
                "error": res.error,
            })
            if outcome == "ok":
                return res, attempts
            last = res
        return last, attempts
```

- [ ] **Step 4: Update the call site in `run()` to unpack the tuple and store attempts**

In `pipeline.py:run()`, replace the existing field loop (currently at lines 95–119):

```python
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
            meta[field] = {
                "strategy": result.strategy,
                "raw_value": _shorten(result.raw_value),
                "source_path": result.source_path,
                "validation_status":
                    ValidationStatus.VALID.value if result.found
                    else ValidationStatus.MISSING.value,
                "attempts": attempts,
                "processed_at": datetime.now(tz=timezone.utc).isoformat(),
            }
            if result.found:
                extracted[field] = result.raw_value
            else:
                errors.append(ExtractionError(
                    field=field,
                    strategies_attempted=[s.strategy for s in strategies],
                    reason=result.error or "no strategy matched",
                ))
```

- [ ] **Step 5: Update `_ensure_derived_meta` so derived-field meta also carries an `attempts` key**

Find `_ensure_derived_meta` in `pipeline.py` (currently around lines 364–395). Replace the `meta[field] = {...}` literal with:

```python
            meta[field] = {
                "strategy": f"derived[{source}]" if source else "derived",
                "raw_value": None,
                "source_path": source,
                "validation_status": ValidationStatus.VALID.value,
                "attempts": [],
                "processed_at": datetime.now(tz=timezone.utc).isoformat(),
            }
```

Empty `attempts` list reflects that derived fields are assembled, not extracted.

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd packages/normalization && python -m pytest tests/test_pipeline_iterative_fallback.py -v`
Expected: PASS (5 new tests, plus the 16 helper tests still pass).

- [ ] **Step 7: Run the full suite — particularly the per-portal regression**

Run: `make test-normalization`
Expected: All tests pass. The seven `test_pipeline_per_portal.py` cases do not assert on `extraction_metadata` shape, so the added `attempts` key is invisible to them. The winning-strategy semantics are unchanged for any field whose first strategy produces a non-blank result.

- [ ] **Step 8: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/pipeline.py \
        packages/normalization/tests/test_pipeline_iterative_fallback.py
git commit -m "$(cat <<'EOF'
Normalization (M2.1): iterative fall-through on miss/blank/error + attempts trail.

_try_strategies now returns (result, attempts) where attempts records
every tried strategy with its outcome (ok/miss/blank/error). The loop
falls through on miss, blank, and error; only an "ok" outcome stops
iteration. extraction_metadata[<field>].attempts surfaces the trail.

Derived-field meta (salary_currency from Ashby) carries an empty
attempts list so consumers can rely on the key existing.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 9: Populate `ctx.extracted` during the pipeline run

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/pipeline.py`
- Test: `packages/normalization/tests/test_pipeline_recursive_extraction.py` *(new)*

- [ ] **Step 1: Write the failing test**

Create `packages/normalization/tests/test_pipeline_recursive_extraction.py`:

```python
from __future__ import annotations

from jobfitengine_normalization import NormalizationPipeline
from jobfitengine_normalization.config import FieldMappingConfig, FieldStrategy


def _envelope(raw: dict) -> dict:
    return {
        "portal_id": "test", "external_id": "rec-1",
        "canonical_url": "https://e.example/rec-1",
        "content_hash": "sha256:test", "raw": raw,
    }


def test_regex_reads_extracted_field_populated_earlier_in_loop() -> None:
    cfg = FieldMappingConfig(fields={
        "title": [FieldStrategy(strategy="jsonpath", path="raw.title")],
        "description_html": [FieldStrategy(strategy="jsonpath", path="raw.description")],
        "description_plain": [
            FieldStrategy(strategy="html_to_text", path="extracted.description_html"),
        ],
        "salary_min_raw": [
            FieldStrategy(strategy="regex",
                          path="extracted.description_plain",
                          pattern=r"Salary[:\s]+\$?([0-9,]+)"),
        ],
    })
    envelope = _envelope({
        "title": "Backend Engineer",
        "description": "<p>We pay competitively. Salary: $90000 per year.</p>",
    })
    nv = NormalizationPipeline(normalizer_version="t").run(envelope=envelope, config=cfg)

    assert nv.title == "Backend Engineer"
    salary_meta = nv.extraction_metadata["salary_min_raw"]
    assert salary_meta["raw_value"] == "90000"
    assert "extracted.description_plain" in (salary_meta["source_path"] or "")


def test_chain_records_extracted_source_in_attempts() -> None:
    cfg = FieldMappingConfig(fields={
        "description_html": [FieldStrategy(strategy="jsonpath", path="raw.description")],
        "description_plain": [
            FieldStrategy(strategy="html_to_text", path="extracted.description_html"),
        ],
    })
    envelope = _envelope({"description": "<p>hello world</p>"})
    nv = NormalizationPipeline(normalizer_version="t").run(envelope=envelope, config=cfg)

    attempts = nv.extraction_metadata["description_plain"]["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["outcome"] == "ok"
    assert attempts[0]["strategy"] == "html_to_text"
    assert "extracted.description_html" in (attempts[0]["source_path"] or "")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/normalization && python -m pytest tests/test_pipeline_recursive_extraction.py -v`
Expected: FAIL — `extracted.description_html` resolves to `None` because the pipeline doesn't yet seed `ctx.extracted`.

- [ ] **Step 3: Wire `ctx.extracted` in `pipeline.run`**

In `packages/normalization/src/jobfitengine_normalization/pipeline.py`, modify the `run()` method. Replace the existing initialization block at the top (currently `pipeline.py:84–88`):

```python
        raw = envelope.get("raw") or {}
        ctx = ExtractorContext(raw=raw, envelope=envelope)
        meta: dict[str, Any] = {}
        errors: list[ExtractionError] = []
        extracted: dict[str, Any] = {}
```

with:

```python
        raw = envelope.get("raw") or {}
        extracted: dict[str, Any] = {}
        # Single shared dict: extractors read it via `extracted.<field>`,
        # _assemble consumes it downstream. Avoids drift between two copies.
        ctx = ExtractorContext(raw=raw, envelope=envelope, extracted=extracted)
        meta: dict[str, Any] = {}
        errors: list[ExtractionError] = []
```

The existing `extracted[field] = result.raw_value` assignment (inside the field loop, written in Task 8) now mutates the same dict that `ctx.extracted` points at, so later iterations of the loop see prior values. No additional code change is needed inside the loop.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd packages/normalization && python -m pytest tests/test_pipeline_recursive_extraction.py -v`
Expected: PASS (both tests).

- [ ] **Step 5: Run the full suite — confirm seven portal fixtures still pass**

Run: `make test-normalization`
Expected: All tests pass. The seven portal configs declare fields in an order where no field depends on `extracted.*` today, so seeding the dict has no observable effect on them.

- [ ] **Step 6: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/pipeline.py \
        packages/normalization/tests/test_pipeline_recursive_extraction.py
git commit -m "$(cat <<'EOF'
Normalization (M2.1): share the extracted dict with ExtractorContext.

The pipeline now seeds ctx.extracted with the same dict it populates
field-by-field, so a later strategy declaring `path: extracted.<prior>`
sees the value produced by an earlier iteration of the loop. _assemble
continues to consume the same dict downstream — no drift between two
copies.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 10: Forward-reference handling test

**Files:**
- Create: `packages/normalization/tests/test_pipeline_forward_reference.py`

- [ ] **Step 1: Write the test**

Create `packages/normalization/tests/test_pipeline_forward_reference.py`:

```python
from __future__ import annotations

from jobfitengine_normalization import NormalizationPipeline
from jobfitengine_normalization.config import FieldMappingConfig, FieldStrategy


def _envelope(raw: dict) -> dict:
    return {
        "portal_id": "test", "external_id": "fr-1",
        "canonical_url": "https://e.example/fr-1",
        "content_hash": "sha256:test", "raw": raw,
    }


def test_forward_reference_to_undeclared_field_falls_through() -> None:
    cfg = FieldMappingConfig(fields={
        "salary_min_raw": [
            FieldStrategy(strategy="regex",
                          path="extracted.description_plain",   # never declared
                          pattern=r"\$([0-9]+)"),
            FieldStrategy(strategy="regex",
                          path="raw.body",
                          pattern=r"\$([0-9]+)"),
        ],
    })
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"body": "we pay $50000"}), config=cfg,
    )
    outcomes = [a["outcome"] for a in nv.extraction_metadata["salary_min_raw"]["attempts"]]
    # First attempt resolves to None -> regex errors with "did not resolve to a string".
    assert outcomes[0] in {"miss", "error"}
    assert outcomes[-1] == "ok"
    assert nv.extraction_metadata["salary_min_raw"]["raw_value"] == "50000"


def test_forward_reference_to_failed_upstream_field_falls_through() -> None:
    cfg = FieldMappingConfig(fields={
        "description_html": [
            FieldStrategy(strategy="jsonpath", path="raw.description"),  # missing -> miss
        ],
        "description_plain": [
            FieldStrategy(strategy="html_to_text",
                          path="extracted.description_html"),  # upstream failed
            FieldStrategy(strategy="jsonpath", path="raw.body"),  # fallback
        ],
    })
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"body": "fallback text"}), config=cfg,
    )
    outcomes = [a["outcome"] for a in nv.extraction_metadata["description_plain"]["attempts"]]
    assert outcomes[-1] == "ok"
    assert nv.extraction_metadata["description_plain"]["raw_value"] == "fallback text"


def test_all_strategies_failing_via_forward_ref_emits_extraction_error() -> None:
    cfg = FieldMappingConfig(fields={
        "salary_min_raw": [
            FieldStrategy(strategy="regex",
                          path="extracted.never_declared",
                          pattern=r"\$([0-9]+)"),
        ],
    })
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({}), config=cfg,
    )
    assert any(err.field == "salary_min_raw" for err in nv.extraction_errors)
```

- [ ] **Step 2: Run tests**

Run: `cd packages/normalization && python -m pytest tests/test_pipeline_forward_reference.py -v`
Expected: PASS — the machinery from Task 9 already supports this; this task only locks the behavior in tests.

- [ ] **Step 3: Run the full suite**

Run: `make test-normalization`
Expected: All tests pass.

- [ ] **Step 4: Commit**

```bash
git add packages/normalization/tests/test_pipeline_forward_reference.py
git commit -m "$(cat <<'EOF'
Normalization (M2.1): test forward-reference & failed-upstream fall-through.

Locks the behavior that `extracted.X` referenced before X is declared
(or for a field whose own extraction failed) resolves to None and the
dependent strategy is counted as a miss/error, letting the iterative
loop fall through to the next strategy.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 11: Document recursive/iterative extraction in the component README

**Files:**
- Modify: `docs/components/normalization/README.md`

- [ ] **Step 1: Update the "Extractor strategies" table to include `html_to_text`**

Find the existing strategies table in `docs/components/normalization/README.md` (around line 101). Insert a new row between `html_to_markdown` and `regex`:

```markdown
| `html_to_text` | Sanitized HTML → collapsed plain text | When the canonical column is `description_plain` and the portal exposes only HTML |
```

- [ ] **Step 2: Add a new section "Recursive extraction (`extracted.*` paths)" right after the strategies table**

```markdown
## Recursive extraction (`extracted.*` paths)

Any strategy that accepts a `path:` argument can read from a previously
extracted field by prefixing the path with `extracted.`. Fields are
extracted in the order they appear under `fields:` in the YAML — author
responsibility to place derived fields after their sources.

```yaml
fields:
  description_html:
    - {strategy: jsonpath, path: raw.description}

  description_plain:
    - {strategy: jsonpath, path: raw.description_plain}              # if portal has it
    - {strategy: html_to_text, path: extracted.description_html}     # else derive

  salary_min_raw:
    - {strategy: regex, path: extracted.description_plain,
       pattern: 'salary[:\s]+\$?([0-9,]+)'}
```

A reference to `extracted.X` for an undeclared or failed-upstream field
resolves to `None`; the dependent strategy is counted as a miss or
error, and the iterative loop falls through to the next configured
strategy.
```

- [ ] **Step 3: Add a new section "Iterative fallback semantics" below the recursive section**

```markdown
## Iterative fallback semantics

Each entry in `fields[<name>]` is tried in declaration order. The loop
stops on the first **ok** outcome; **miss**, **blank**, and **error**
all fall through.

| Outcome | Trigger |
|---|---|
| `ok` | Strategy returned `found=True` and the value is not blank |
| `miss` | Strategy returned `found=False`, no error |
| `blank` | Strategy returned `found=True` but value is `None`, whitespace-only string, or empty list/dict/set |
| `error` | Strategy returned `error` and `found=False` |

Numeric zero and `False` are **not** blank — they remain valid extracted
values for fields like `salary_min` or `relocation_offered`.

Every attempted strategy is recorded in
`extraction_metadata.<field>.attempts`, ending with the winning attempt:

```json
{
  "strategy": "regex",
  "source_path": "regex:salary[:\\s]+\\$?([0-9,]+) on extracted.description_plain",
  "attempts": [
    {"strategy": "regex", "source_path": "...", "outcome": "miss",  "error": null},
    {"strategy": "regex", "source_path": "...", "outcome": "ok",    "error": null}
  ]
}
```
```

- [ ] **Step 4: Flip the M2.1 status line at the top of the README**

Locate the iteration table introduced earlier in this milestone (around the top of the file):

```markdown
> | M2.1 (recursive & iterative) | [`2026-05-17-recursive-iterative-extraction-design.md`](../../superpowers/specs/2026-05-17-recursive-iterative-extraction-design.md) | _pending_ |
```

Replace with:

```markdown
> | M2.1 (recursive & iterative) | [`2026-05-17-recursive-iterative-extraction-design.md`](../../superpowers/specs/2026-05-17-recursive-iterative-extraction-design.md) | [`2026-05-17-recursive-iterative-extraction.md`](../../superpowers/plans/2026-05-17-recursive-iterative-extraction.md) |
```

And in the same status block update the M2.1 line from `design approved, implementation pending` to `implemented`:

```markdown
> - **M2.1 (recursive & iterative extraction):** implemented.
>   Adds `extracted.<field>` path syntax, blank-aware iterative fall-through with
>   per-attempt provenance, and an `html_to_text` extractor.
```

- [ ] **Step 5: Commit**

```bash
git add docs/components/normalization/README.md
git commit -m "$(cat <<'EOF'
Normalization (M2.1): document recursive & iterative extraction in README.

Adds html_to_text to the strategies table, two new sections explaining
extracted.* paths and the iterative fall-through semantics, and flips
the M2.1 status line from 'design approved' to 'implemented'.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 12: Add a recursive-example comment to `portals.example.yml`

**Files:**
- Modify: `config/portals.example.yml`

- [ ] **Step 1: Locate a suitable portal to annotate**

The `actiris-brussels` portal already declares `description_html` (jsonpath from `raw.body_html`) and `description_plain` (jsonpath from `raw.body_text`). It is the natural place to demonstrate that — when a portal lacks `body_text` — the same `description_plain` slot could be derived from `extracted.description_html` via `html_to_text`. Add the annotation **as a YAML comment** so the existing behavior stays unchanged.

- [ ] **Step 2: Add the comment block**

In `config/portals.example.yml`, find the `actiris-brussels` portal's `normalization:` block (around line 390). Just above the existing `description_plain:` line, insert:

```yaml
        # Recursive extraction example (M2.1): for portals that only expose
        # HTML and no plain text, derive description_plain from the just-
        # extracted description_html via the html_to_text strategy. Actiris
        # exposes raw.body_text directly so we keep the jsonpath here; the
        # fallback below shows the recursive form. Strategies are tried in
        # declaration order and fall through on miss/blank/error.
        #
        # description_plain:
        #   - {strategy: jsonpath, path: raw.body_text}
        #   - {strategy: html_to_text, path: extracted.description_html}
```

(Leave the actual `description_plain: [...]` line beneath it unchanged.)

- [ ] **Step 3: Run the per-portal regression to confirm zero behavior change**

Run: `cd packages/normalization && python -m pytest tests/test_pipeline_per_portal.py -v`
Expected: All seven portals still pass — the comment doesn't change parsed YAML.

- [ ] **Step 4: Commit**

```bash
git add config/portals.example.yml
git commit -m "$(cat <<'EOF'
Normalization (M2.1): document extracted.* recursive form on actiris config.

Adds a commented example showing how a portal lacking plain-text output
could derive description_plain from extracted.description_html via the
new html_to_text strategy. Actual extraction order is unchanged.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 13: Add forward pointer in the M2 spec

**Files:**
- Modify: `docs/superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md`

- [ ] **Step 1: Insert pointer near the top of the spec**

Locate the metadata header at the top of `docs/superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md`:

```markdown
# Extraction & Normalization Pipeline — MVP Design

**Date:** 2026-05-16
**Component:** `packages/normalization` (new) + canonical job schema in `apps/api/app/models/`
**Status:** Design approved; ready for implementation plan.
**Author:** brainstormed via superpowers:brainstorming
**Upstream spec:** ...
```

Insert immediately after the `**Upstream spec:**` line:

```markdown
**Follow-up (M2.1):** Recursive & iterative extraction — see [`2026-05-17-recursive-iterative-extraction-design.md`](2026-05-17-recursive-iterative-extraction-design.md).
```

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md
git commit -m "$(cat <<'EOF'
Normalization (M2): forward-pointer from MVP spec to M2.1 design.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 14: Final verification

**Files:** none (verification only)

- [ ] **Step 1: Run the full normalization test suite**

Run: `make test-normalization`
Expected: All tests pass — including the new files (`test_extractor_base.py`, `test_extractor_html_to_text.py`, `test_pipeline_iterative_fallback.py`, `test_pipeline_recursive_extraction.py`, `test_pipeline_forward_reference.py`) and the seven per-portal regressions.

- [ ] **Step 2: Run the normalization demo end-to-end**

Run: `make normalize-demo`
Expected: Completes without error and writes a fresh summary to `data/processed/normalization/_summary.json`. Inspect that file to confirm the seven portals all produced output. The new `attempts` key should appear in every per-field meta entry.

```bash
jq '.[0] | .[].extraction_metadata.title.attempts' data/processed/normalization/_summary.json | head -20
```

Expected: each entry is a list with at least one element whose `outcome` is `"ok"`.

- [ ] **Step 3: Run the linter**

Run: `make lint-normalization`
Expected: No warnings on the new files; existing files unchanged in style.

- [ ] **Step 4: Final commit hygiene check**

Run: `git log --oneline ff6c5ab..HEAD`
Expected: A clean linear history of the milestone, each commit referencing `Normalization (M2.1):`.

If any commit needs squashing or rewording, do not do it on this branch unless explicitly instructed — defer to PR-merge time.

- [ ] **Step 5: Hand off**

Branch is ready for review. The completion summary should mention:
- Number of new tests added (≥ 28)
- Confirmation that the seven per-portal regressions still pass byte-for-byte (modulo the new `attempts` key in `extraction_metadata`)
- That `html_to_text` is now a registered strategy
- The commented `actiris` example in `portals.example.yml` and the README updates

---

## Self-review checklist (for the plan author)

- [x] Every spec section §1–§12 maps to at least one task:
  - §1 Context / §2 Objective: covered implicitly (the entire plan delivers the objective).
  - §3 Decisions: each decision implemented in Tasks 1–9.
  - §4 Config & path syntax: Tasks 1, 2, 3, 9 (mechanism) + Task 12 (example).
  - §5 Runtime data flow: Task 9.
  - §6 Components & file-level changes: Tasks 1–8.
  - §7 Iterative fallback semantics: Tasks 7 + 8.
  - §8 Edge cases: Tasks 8, 9, 10.
  - §9 Testing (six items): all six covered (Tasks 2, 5, 8, 9, 10, 14).
  - §10 Out of scope / deferred: not implementation work; documented in spec only.
  - §11 Docs touched: Tasks 11, 12, 13.
  - §12 Definition of done: Task 14.
- [x] No placeholders (no TBD / "add appropriate error handling" / "similar to Task N" references).
- [x] Type consistency: `_resolve_path(path: str, ctx: ExtractorContext) -> Any` used consistently across Tasks 2, 3, 5; `_try_strategies` signature change in Task 8 has matching call-site update in the same task; `attempts: list[dict[str, Any]]` shape consistent across Tasks 8, 9, 10, 11.
