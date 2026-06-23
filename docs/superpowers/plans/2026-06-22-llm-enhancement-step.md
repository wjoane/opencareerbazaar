# Single-call LLM Enhancement Step Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace ~19 per-field LLM calls per job posting with one decoupled enhancement task that fills every still-missing field in a single completion call, while keeping the per-field `llm` strategy available.

**Architecture:** Normalization persists deterministic (and any per-field `llm`) fields, then enqueues a new `enhance_version` task instead of dedup. The enhance task reads the persisted `job_versions` row, identifies which configured fields are still NULL, auto-composes one prompt from the existing per-field prompt YAMLs, makes one `complete_text` call returning a JSON object, parses each field via the existing `jsonpath` extractor + a coercion registry, updates only the NULL columns, then creates the `DedupJob` and enqueues dedup. The outbox chain becomes `normalizer_jobs → enhancer_jobs → dedup_jobs`.

**Tech Stack:** Python 3.12, Pydantic 2, SQLAlchemy 2 + Alembic, Celery, pytest. Prompts are versioned YAML in `packages/ai`; the LLM gateway is `jobfitengine_llm_gateway` (LiteLLM proxy); the deterministic extractors/coercers live in `packages/normalization`.

## Global Constraints

- Python 3.12+. Use Pydantic for all contracts; validate every structured LLM output.
- All model calls go through the `jobfitengine_llm_gateway` `CompletionClient` abstraction. Never call a provider directly.
- **Never log prompt text or completion/response text** (job descriptions are sensitive). Log only `prompt_key`, `model`, outcome, latency, counts.
- Tests must not call real LLMs — use `DeterministicFakeCompletionClient`.
- Logging uses the facade only: `from jobfitengine_shared.logging import get_logger`; `log = get_logger("normalization", "general")`. Levels are `trace/debug/info/warn/error/fatal`; static message + keyword context (`log.info("x", n=1)`), exceptions via `exc=`.
- Database: every schema change needs an Alembic migration; UUID PKs; UTC timestamps; NULL is the only "unknown" (no `unspecified`/`unknown` sentinels).
- Package dependency rule (M14): pipeline packages import only `jobfitengine_shared` from each other; `jobfitengine_ai` and `jobfitengine_llm_gateway` are allowed dependencies of `jobfitengine_normalization`.
- Branch: `feature/M15-llm-enhancement-step` (already created and checked out). Small, reviewable commits per task.
- Run the full suite with `make test` and lint with `make lint` (Docker). Per-task targeted runs use `python -m pytest <path> -v` from the repo root.
- Spec: `docs/superpowers/specs/2026-06-22-llm-enhancement-step-design.md`.

---

## File Structure

**Create:**
- `packages/ai/src/jobfitengine_ai/prompts/compose.py` — `ComposedPrompt` + `EnhancementPromptBuilder` (assembles one prompt from per-field specs + a scaffold).
- `packages/ai/src/jobfitengine_ai/prompts/library/enhancement/default.yaml` — the scaffold prompt.
- `packages/ai/tests/test_prompt_compose.py`
- `packages/normalization/src/jobfitengine_normalization/enhancement/__init__.py`
- `packages/normalization/src/jobfitengine_normalization/enhancement/json_parse.py` — tolerant `parse_json_object`.
- `packages/normalization/src/jobfitengine_normalization/enhancement/pipeline.py` — `EnhancementPipeline` + `EnhancementResult`.
- `packages/normalization/tests/test_json_parse.py`
- `packages/normalization/tests/test_enhancement_config.py`
- `packages/normalization/tests/test_enhancement_pipeline.py`
- `apps/api/alembic/versions/0009_enhancer_jobs.py`
- `apps/api/app/workers/enhancement_tasks.py` — `enhance_version_callable` + `enhance_version` task.
- `apps/api/tests/test_enhancement_tasks.py`

**Modify:**
- `packages/normalization/src/jobfitengine_normalization/normalizers/coerce.py` — add `ENHANCEMENT_FIELD_COERCERS`.
- `packages/normalization/src/jobfitengine_normalization/config.py` — add `EnhancementConfig` + `load_enhancement_configs`.
- `packages/normalization/src/jobfitengine_normalization/__init__.py` — export the new public names.
- `packages/ai/src/jobfitengine_ai/prompts/__init__.py` — export `EnhancementPromptBuilder`, `ComposedPrompt`.
- `apps/api/app/models/ingestion.py` — add `EnhancerJob` model.
- `apps/api/app/services/normalization/service.py` — create `EnhancerJob` instead of `DedupJob`; reset branch keys off `EnhancerJob`.
- `apps/api/app/workers/normalization_tasks.py` — enqueue `enhance_version` instead of `deduplicate_version`.
- `apps/api/app/workers/celery_app.py` — register the new task module + route.
- `config/portals.example.yml`, `config/portals.yml` — move bulk LLM fields into `enhancement:` blocks; keep one per-field `llm` example.
- `config/portals-yml-reference.md`, `packages/normalization/README.md`, `packages/ai/README.md` — docs.

---

## Task 1: Enhancement prompt composer (`packages/ai`)

**Files:**
- Create: `packages/ai/src/jobfitengine_ai/prompts/compose.py`
- Create: `packages/ai/src/jobfitengine_ai/prompts/library/enhancement/default.yaml`
- Modify: `packages/ai/src/jobfitengine_ai/prompts/__init__.py`
- Test: `packages/ai/tests/test_prompt_compose.py`

**Interfaces:**
- Consumes: `get_prompt(key) -> PromptTemplate` and `PromptError` from `jobfitengine_ai.prompts`; `PromptTemplate` fields `version: int`, `model: str | None`, `description: str`, `allowed_outputs: tuple[str,...] | None`, `refusal_output: str | None`, `render(values: dict[str,str]) -> str`.
- Produces: `ComposedPrompt(prompt: str, version: int, model: str | None, expected_keys: tuple[str,...], allowed_outputs: dict[str, tuple[str,...] | None])` and `EnhancementPromptBuilder().build(scaffold_key: str, field_keys: Sequence[str], content: Mapping[str, str]) -> ComposedPrompt`. Per-field specs are loaded by the convention `normalization/<field>`.

- [ ] **Step 1: Create the scaffold prompt YAML**

`packages/ai/src/jobfitengine_ai/prompts/library/enhancement/default.yaml`:

```yaml
key: enhancement/default
version: 1
description: Fill missing job fields in one pass; return a single JSON object.
input_vars:
  - title
  - description_plain
  - field_specs
template: |
  You are extracting structured fields from a job posting. Return a SINGLE JSON
  object and nothing else: no prose, no markdown code fences. For each field
  listed below, output exactly one of its allowed values. If the posting does
  not let you determine a field, set that field to null. Never invent values.

  Fields to extract (json_key: instruction):
  {field_specs}

  Job title:
  {title}

  Job description:
  {description_plain}
```

- [ ] **Step 2: Write the failing test**

`packages/ai/tests/test_prompt_compose.py`:

```python
from __future__ import annotations

import pytest

from jobfitengine_ai.prompts import ComposedPrompt, EnhancementPromptBuilder, PromptError


def test_build_composes_field_specs_and_content():
    composed = EnhancementPromptBuilder().build(
        "enhancement/default",
        ["seniority", "remote_policy"],
        {"title": "Senior Engineer", "description_plain": "Lead our backend team."},
    )
    assert isinstance(composed, ComposedPrompt)
    assert composed.expected_keys == ("seniority", "remote_policy")
    # The shared job content is injected exactly once.
    assert "Senior Engineer" in composed.prompt
    assert "Lead our backend team." in composed.prompt
    # Each field contributes an instruction line keyed by its name.
    assert "seniority:" in composed.prompt
    assert "remote_policy:" in composed.prompt
    # Allowed values are surfaced, refusal token excluded.
    assert "senior" in composed.prompt
    assert "cannot_determine" not in composed.prompt
    # Scaffold version + (absent) model override are surfaced.
    assert composed.version == 1
    assert composed.model is None
    assert composed.allowed_outputs["remote_policy"] == (
        "remote", "hybrid", "onsite", "cannot_determine",
    )


def test_build_unknown_field_raises():
    with pytest.raises(PromptError):
        EnhancementPromptBuilder().build(
            "enhancement/default", ["not_a_real_field"],
            {"title": "x", "description_plain": "y"},
        )


def test_build_missing_content_var_raises():
    # Scaffold needs `title`; omitting it must fail loudly, not render "{title}".
    with pytest.raises(PromptError):
        EnhancementPromptBuilder().build(
            "enhancement/default", ["seniority"], {"description_plain": "y"},
        )
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python -m pytest packages/ai/tests/test_prompt_compose.py -v`
Expected: FAIL with `ImportError: cannot import name 'EnhancementPromptBuilder'`.

- [ ] **Step 4: Implement the composer**

`packages/ai/src/jobfitengine_ai/prompts/compose.py`:

```python
"""Compose one enhancement prompt from per-field prompt specs + a scaffold.

The scaffold supplies the shared job content and the JSON output contract; each
field contributes a compact instruction line built from its own per-field
prompt YAML (loaded by the convention ``normalization/<field>``). No
normalization import: ``build`` takes plain mappings and returns a value object.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .registry import get_prompt


@dataclass(frozen=True, slots=True)
class ComposedPrompt:
    prompt: str
    version: int
    model: str | None
    expected_keys: tuple[str, ...]
    allowed_outputs: dict[str, tuple[str, ...] | None]


class EnhancementPromptBuilder:
    """Assemble a single prompt asking for several fields as one JSON object."""

    def build(
        self,
        scaffold_key: str,
        field_keys: Sequence[str],
        content: Mapping[str, str],
    ) -> ComposedPrompt:
        scaffold = get_prompt(scaffold_key)
        specs: list[str] = []
        allowed: dict[str, tuple[str, ...] | None] = {}
        for field in field_keys:
            tmpl = get_prompt(f"normalization/{field}")
            allowed[field] = tmpl.allowed_outputs
            specs.append(self._field_line(field, tmpl))
        values = {**content, "field_specs": "\n".join(specs)}
        prompt = scaffold.render(values)
        return ComposedPrompt(
            prompt=prompt,
            version=scaffold.version,
            model=scaffold.model,
            expected_keys=tuple(field_keys),
            allowed_outputs=allowed,
        )

    @staticmethod
    def _field_line(field: str, tmpl) -> str:  # tmpl: PromptTemplate
        if tmpl.allowed_outputs:
            options = ", ".join(
                v for v in tmpl.allowed_outputs if v != tmpl.refusal_output
            )
            return f"- {field}: {tmpl.description} Allowed values: {options}. Use null if unknown."
        return f"- {field}: {tmpl.description} Use null if unknown."


__all__ = ["ComposedPrompt", "EnhancementPromptBuilder"]
```

- [ ] **Step 5: Export from the prompts package**

Modify `packages/ai/src/jobfitengine_ai/prompts/__init__.py`:

```python
from __future__ import annotations

from .compose import ComposedPrompt, EnhancementPromptBuilder
from .model import PromptError, PromptTemplate
from .registry import get_prompt

__all__ = [
    "ComposedPrompt",
    "EnhancementPromptBuilder",
    "PromptError",
    "PromptTemplate",
    "get_prompt",
]
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m pytest packages/ai/tests/test_prompt_compose.py -v`
Expected: PASS (3 passed).

- [ ] **Step 7: Commit**

```bash
git add packages/ai/src/jobfitengine_ai/prompts/compose.py \
        packages/ai/src/jobfitengine_ai/prompts/library/enhancement/default.yaml \
        packages/ai/src/jobfitengine_ai/prompts/__init__.py \
        packages/ai/tests/test_prompt_compose.py
git commit -m "M15: enhancement prompt composer + scaffold prompt"
```

---

## Task 2: Enhancement coercion registry (`packages/normalization`)

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/normalizers/coerce.py`
- Test: `packages/normalization/tests/test_coerce.py` (append)

**Interfaces:**
- Consumes: existing `CANONICAL_FIELD_COERCERS`, `make_enum_coercer`, `to_bool`, `to_clean_str` from `coerce.py`; `EmploymentType`, `ContractTerm`, `RemotePolicy` from `jobfitengine_shared.enums`.
- Produces: `ENHANCEMENT_FIELD_COERCERS: dict[str, Coercer]` — a superset of `CANONICAL_FIELD_COERCERS` covering all enhanceable fields.

- [ ] **Step 1: Write the failing test**

Append to `packages/normalization/tests/test_coerce.py`:

```python
def test_enhancement_field_coercers_superset_of_canonical():
    from jobfitengine_normalization.normalizers.coerce import (
        CANONICAL_FIELD_COERCERS,
        ENHANCEMENT_FIELD_COERCERS,
    )

    # Superset: every canonical field is present.
    assert set(CANONICAL_FIELD_COERCERS).issubset(ENHANCEMENT_FIELD_COERCERS)
    # The _assemble-only fields are added.
    for f in (
        "employment_type", "contract_term", "remote_policy",
        "category", "job_team", "job_department", "skills_raw",
        "salary_equity", "salary_commission",
    ):
        assert f in ENHANCEMENT_FIELD_COERCERS


def test_enhancement_coercers_canonicalize_and_reject():
    from jobfitengine_shared.enums import EmploymentType, RemotePolicy
    from jobfitengine_normalization.normalizers.coerce import ENHANCEMENT_FIELD_COERCERS

    assert ENHANCEMENT_FIELD_COERCERS["employment_type"]("full_time") is EmploymentType.FULL_TIME
    assert ENHANCEMENT_FIELD_COERCERS["remote_policy"]("remote") is RemotePolicy.REMOTE
    # Refusal token / unknown value -> None (NULL over a sentinel).
    assert ENHANCEMENT_FIELD_COERCERS["remote_policy"]("cannot_determine") is None
    assert ENHANCEMENT_FIELD_COERCERS["salary_equity"]("yes") is True
    assert ENHANCEMENT_FIELD_COERCERS["category"]("  Sales  ") == "Sales"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest packages/normalization/tests/test_coerce.py -k enhancement -v`
Expected: FAIL with `ImportError: cannot import name 'ENHANCEMENT_FIELD_COERCERS'`.

- [ ] **Step 3: Implement the registry**

In `packages/normalization/src/jobfitengine_normalization/normalizers/coerce.py`, extend the import line and append the registry.

Change the shared-enums import (currently line 15) to add three enums:

```python
from jobfitengine_shared.enums import (
    ContractTerm,
    EducationLevel,
    EmploymentType,
    RemotePolicy,
    Seniority,
    VisaSponsorship,
    WfaPolicy,
)
```

After the existing `CANONICAL_FIELD_COERCERS` definition, add:

```python
# Superset used only by the post-normalization enhancement pipeline. It adds the
# fields whose canonical coercion otherwise lives inside NormalizationPipeline.
# _assemble (employment_type/contract_term/remote_policy enums, the clean_string
# text fields, and the salary booleans), so the enhancement step can fill any
# enhanceable column directly. CANONICAL_FIELD_COERCERS and normalization
# behavior are intentionally left untouched.
ENHANCEMENT_FIELD_COERCERS: dict[str, Coercer] = {
    **CANONICAL_FIELD_COERCERS,
    "employment_type": make_enum_coercer(EmploymentType),
    "contract_term": make_enum_coercer(ContractTerm),
    "remote_policy": make_enum_coercer(RemotePolicy),
    "category": to_clean_str,
    "job_team": to_clean_str,
    "job_department": to_clean_str,
    "skills_raw": to_clean_str,
    "salary_equity": to_bool,
    "salary_commission": to_bool,
}
```

Add `"ENHANCEMENT_FIELD_COERCERS"` to the module `__all__` list.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest packages/normalization/tests/test_coerce.py -v`
Expected: PASS (all coerce tests, including the two new ones).

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/normalizers/coerce.py \
        packages/normalization/tests/test_coerce.py
git commit -m "M15: ENHANCEMENT_FIELD_COERCERS registry"
```

---

## Task 3: Tolerant JSON object parser (`packages/normalization`)

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/enhancement/__init__.py`
- Create: `packages/normalization/src/jobfitengine_normalization/enhancement/json_parse.py`
- Test: `packages/normalization/tests/test_json_parse.py`

**Interfaces:**
- Produces: `parse_json_object(text: str) -> dict[str, Any] | None` — returns the first top-level JSON object found in `text` (tolerating markdown fences and surrounding prose), or `None` when no valid object is present.

- [ ] **Step 1: Create the package marker**

`packages/normalization/src/jobfitengine_normalization/enhancement/__init__.py`:

```python
"""Post-normalization LLM enhancement: gap-fill canonical fields in one call."""
```

- [ ] **Step 2: Write the failing test**

`packages/normalization/tests/test_json_parse.py`:

```python
from __future__ import annotations

from jobfitengine_normalization.enhancement.json_parse import parse_json_object


def test_bare_object():
    assert parse_json_object('{"a": 1, "b": "x"}') == {"a": 1, "b": "x"}


def test_fenced_object():
    text = '```json\n{"seniority": "senior"}\n```'
    assert parse_json_object(text) == {"seniority": "senior"}


def test_object_embedded_in_prose():
    text = 'Sure! Here you go:\n{"remote_policy": "remote"}\nHope that helps.'
    assert parse_json_object(text) == {"remote_policy": "remote"}


def test_nested_braces_kept_intact():
    assert parse_json_object('{"a": {"b": 2}}') == {"a": {"b": 2}}


def test_garbage_returns_none():
    assert parse_json_object("not json at all") is None


def test_empty_returns_none():
    assert parse_json_object("") is None


def test_json_array_returns_none():
    # Contract is a single object; a top-level array is not accepted.
    assert parse_json_object("[1, 2, 3]") is None
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python -m pytest packages/normalization/tests/test_json_parse.py -v`
Expected: FAIL with `ModuleNotFoundError`/`ImportError`.

- [ ] **Step 4: Implement the parser**

`packages/normalization/src/jobfitengine_normalization/enhancement/json_parse.py`:

```python
"""Tolerant extraction of a single JSON object from model output.

Models wrap JSON in ``` fences or surround it with prose. This locates the
first balanced ``{...}`` span and parses it. Never raises; returns ``None`` when
no valid JSON object is present.
"""

from __future__ import annotations

import json
from typing import Any


def parse_json_object(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    span = _first_object_span(text)
    if span is None:
        return None
    try:
        parsed = json.loads(span)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _first_object_span(text: str) -> str | None:
    """Return the substring of the first balanced top-level ``{...}`` or None.

    Brace counting ignores braces inside double-quoted strings (with escape
    handling) so a ``{`` inside a value does not unbalance the scan.
    """
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest packages/normalization/tests/test_json_parse.py -v`
Expected: PASS (7 passed).

- [ ] **Step 6: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/enhancement/__init__.py \
        packages/normalization/src/jobfitengine_normalization/enhancement/json_parse.py \
        packages/normalization/tests/test_json_parse.py
git commit -m "M15: tolerant JSON object parser for enhancement responses"
```

---

## Task 4: Enhancement config model + loader (`packages/normalization`)

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/config.py`
- Test: `packages/normalization/tests/test_enhancement_config.py`

**Interfaces:**
- Consumes: `ENHANCEMENT_FIELD_COERCERS` (Task 2); existing `ConfigValidationError`, `load_normalization_configs` pattern in `config.py`.
- Produces: `EnhancementConfig(prompt_key: str, timeout_seconds: float | None, fields: list[str])` (frozen, `extra="forbid"`); `load_enhancement_configs(path) -> dict[str, EnhancementConfig]`.

- [ ] **Step 1: Write the failing test**

`packages/normalization/tests/test_enhancement_config.py`:

```python
from __future__ import annotations

import textwrap

import pytest

from jobfitengine_normalization.config import (
    ConfigValidationError,
    EnhancementConfig,
    load_enhancement_configs,
)


def test_enhancement_config_parses_field_list():
    cfg = EnhancementConfig.model_validate(
        {"prompt_key": "enhancement/default", "fields": ["seniority", "remote_policy"]}
    )
    assert cfg.prompt_key == "enhancement/default"
    assert cfg.fields == ["seniority", "remote_policy"]
    assert cfg.timeout_seconds is None


def test_enhancement_config_rejects_unknown_field():
    with pytest.raises(ValueError):
        EnhancementConfig.model_validate(
            {"prompt_key": "enhancement/default", "fields": ["not_a_field"]}
        )


def test_enhancement_config_rejects_empty_fields():
    with pytest.raises(ValueError):
        EnhancementConfig.model_validate(
            {"prompt_key": "enhancement/default", "fields": []}
        )


def test_load_enhancement_configs_reads_block(tmp_path):
    doc = textwrap.dedent(
        """
        portals:
          - id: portal-a
            enhancement:
              prompt_key: enhancement/default
              fields: [seniority, remote_policy]
          - id: portal-b
            normalization:
              fields:
                title: [{strategy: jsonpath, path: raw.title}]
        """
    )
    p = tmp_path / "portals.yml"
    p.write_text(doc, encoding="utf-8")

    configs = load_enhancement_configs(p)
    assert set(configs) == {"portal-a"}  # portal-b has no enhancement block
    assert configs["portal-a"].fields == ["seniority", "remote_policy"]


def test_load_enhancement_configs_missing_portals_key(tmp_path):
    p = tmp_path / "bad.yml"
    p.write_text("not_portals: 1", encoding="utf-8")
    with pytest.raises(ConfigValidationError):
        load_enhancement_configs(p)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest packages/normalization/tests/test_enhancement_config.py -v`
Expected: FAIL with `ImportError: cannot import name 'EnhancementConfig'`.

- [ ] **Step 3: Implement the config model + loader**

In `packages/normalization/src/jobfitengine_normalization/config.py`:

Add an import near the top (after the existing `from .enums import ExtractionStrategy`):

```python
from .normalizers.coerce import ENHANCEMENT_FIELD_COERCERS
```

Add the model after the `FieldMappingConfig` class:

```python
class EnhancementConfig(BaseModel):
    """Per-portal config for the single-call LLM enhancement step.

    ``fields`` lists the canonical fields the generic enhancement call may fill.
    Each must be coercible (a key in ``ENHANCEMENT_FIELD_COERCERS``) and have a
    ``normalization/<field>`` prompt the composer can draw its instruction from.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    prompt_key: str
    timeout_seconds: float | None = None
    fields: list[str]

    @field_validator("fields")
    @classmethod
    def _fields_known_and_non_empty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("enhancement 'fields' must declare at least one field")
        unknown = [f for f in v if f not in ENHANCEMENT_FIELD_COERCERS]
        if unknown:
            raise ValueError(
                f"unknown enhancement field(s) {unknown}; allowed: "
                f"{sorted(ENHANCEMENT_FIELD_COERCERS)}"
            )
        return v
```

Add the loader after `load_normalization_configs`:

```python
def load_enhancement_configs(path: str | Path) -> dict[str, EnhancementConfig]:
    """Return ``{portal_id: EnhancementConfig}`` for every portal with one."""

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "portals" not in data:
        raise ConfigValidationError(f"{path}: missing 'portals' key")

    out: dict[str, EnhancementConfig] = {}
    for entry in data["portals"]:
        portal_id = entry.get("id")
        if not portal_id:
            raise ConfigValidationError(f"portal entry missing 'id': {entry!r}")
        block = entry.get("enhancement")
        if block is None:
            continue
        try:
            out[portal_id] = EnhancementConfig.model_validate(block)
        except ValidationError as exc:
            raise ConfigValidationError(
                f"invalid enhancement block for portal {portal_id!r}: {exc}"
            ) from exc
    return out
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest packages/normalization/tests/test_enhancement_config.py -v`
Expected: PASS (5 passed).

- [ ] **Step 5: Run the existing config tests (no regression)**

Run: `python -m pytest packages/normalization/tests/test_config.py packages/normalization/tests/test_config_prompt_key.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/config.py \
        packages/normalization/tests/test_enhancement_config.py
git commit -m "M15: EnhancementConfig model + load_enhancement_configs"
```

---

## Task 5: Enhancement pipeline (`packages/normalization`)

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/enhancement/pipeline.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/__init__.py`
- Test: `packages/normalization/tests/test_enhancement_pipeline.py`

**Interfaces:**
- Consumes: `EnhancementPromptBuilder`/`ComposedPrompt` (Task 1); `parse_json_object` (Task 3); `EnhancementConfig` (Task 4); `ENHANCEMENT_FIELD_COERCERS` (Task 2); `JsonPathExtractor`, `ExtractorContext`, `FieldStrategy`, `ExtractionError` (existing); `_is_blank`, `_shorten` from `..pipeline`; `CompletionClient`, `LLMGatewayError` from `jobfitengine_llm_gateway`.
- Produces: `EnhancementResult(updated: dict[str, Any], meta: dict[str, dict[str, Any]], errors: list[ExtractionError])`; `EnhancementPipeline(*, completion_client, completion_model, enhancer_version)` with `run(*, version_fields: Mapping[str, Any], content: Mapping[str, str], config: EnhancementConfig) -> EnhancementResult`. Exported from `jobfitengine_normalization`.

- [ ] **Step 1: Write the failing test**

`packages/normalization/tests/test_enhancement_pipeline.py`:

```python
from __future__ import annotations

import json

from jobfitengine_normalization import (
    EnhancementConfig,
    EnhancementPipeline,
    EnhancementResult,
)
from jobfitengine_shared.enums import RemotePolicy, Seniority
from jobfitengine_llm_gateway import DeterministicFakeCompletionClient

CONTENT = {"title": "Senior Engineer", "description_plain": "Lead the backend team."}


def _config(fields):
    return EnhancementConfig.model_validate(
        {"prompt_key": "enhancement/default", "fields": fields}
    )


def _pipeline(client):
    return EnhancementPipeline(
        completion_client=client,
        completion_model="ollama/qwen3:4b",
        enhancer_version="0.1.0",
    )


def test_fills_only_missing_fields():
    client = DeterministicFakeCompletionClient(
        default_response=json.dumps({"seniority": "senior", "remote_policy": "remote"})
    )
    result = _pipeline(client).run(
        version_fields={"seniority": None, "remote_policy": None},
        content=CONTENT,
        config=_config(["seniority", "remote_policy"]),
    )
    assert isinstance(result, EnhancementResult)
    assert result.updated == {
        "seniority": Seniority.SENIOR,
        "remote_policy": RemotePolicy.REMOTE,
    }
    assert result.errors == []
    assert result.meta["seniority"]["strategy"] == "llm_enhancement"
    assert len(client.calls) == 1  # one call for both fields


def test_already_set_field_is_not_a_gap_and_no_call_made():
    client = DeterministicFakeCompletionClient(default_response="{}")
    result = _pipeline(client).run(
        version_fields={"seniority": Seniority.MID},  # already filled
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert client.calls == []  # no gaps -> no LLM call


def test_uncoercible_value_records_error_and_stays_null():
    client = DeterministicFakeCompletionClient(
        default_response=json.dumps({"seniority": "wizard"})  # not a Seniority
    )
    result = _pipeline(client).run(
        version_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors and result.errors[0].field == "seniority"


def test_missing_json_key_leaves_field_null_without_error():
    client = DeterministicFakeCompletionClient(default_response=json.dumps({"seniority": "senior"}))
    result = _pipeline(client).run(
        version_fields={"seniority": None, "remote_policy": None},
        content=CONTENT,
        config=_config(["seniority", "remote_policy"]),
    )
    assert result.updated == {"seniority": Seniority.SENIOR}
    assert "remote_policy" not in result.updated
    assert result.errors == []


def test_non_json_response_returns_empty_with_error():
    client = DeterministicFakeCompletionClient(default_response="sorry, I cannot help")
    result = _pipeline(client).run(
        version_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors and result.errors[0].field == "_enhancement"


def test_does_not_log_prompt_or_response(caplog):
    client = DeterministicFakeCompletionClient(
        default_response=json.dumps({"seniority": "senior"})
    )
    with caplog.at_level("DEBUG"):
        _pipeline(client).run(
            version_fields={"seniority": None}, content=CONTENT,
            config=_config(["seniority"]),
        )
    blob = " ".join(r.getMessage() for r in caplog.records)
    assert "Lead the backend team." not in blob
    assert "senior" not in blob
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest packages/normalization/tests/test_enhancement_pipeline.py -v`
Expected: FAIL with `ImportError: cannot import name 'EnhancementPipeline'`.

- [ ] **Step 3: Implement the pipeline**

`packages/normalization/src/jobfitengine_normalization/enhancement/pipeline.py`:

```python
"""EnhancementPipeline: one completion call to gap-fill canonical fields.

Reuses the deterministic machinery: the JSON response is wrapped as an extractor
envelope, read per field with the existing ``jsonpath`` extractor, then coerced
via ``ENHANCEMENT_FIELD_COERCERS``. Never raises on an LLM/parse problem and
never logs prompt or response text.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field as dc_field
from datetime import datetime, timezone
from time import perf_counter
from typing import Any

from jobfitengine_ai.prompts import EnhancementPromptBuilder
from jobfitengine_llm_gateway import CompletionClient, LLMGatewayError
from jobfitengine_shared.logging import get_logger

from ..config import EnhancementConfig, FieldStrategy
from ..contracts import ExtractionError
from ..extractors.base import ExtractorContext
from ..extractors.jsonpath import JsonPathExtractor
from ..normalizers.coerce import ENHANCEMENT_FIELD_COERCERS
from ..pipeline import _is_blank, _shorten
from .json_parse import parse_json_object

log = get_logger("normalization", "general")

_ENHANCEMENT_STRATEGY = "llm_enhancement"


@dataclass(frozen=True, slots=True)
class EnhancementResult:
    updated: dict[str, Any] = dc_field(default_factory=dict)
    meta: dict[str, dict[str, Any]] = dc_field(default_factory=dict)
    errors: list[ExtractionError] = dc_field(default_factory=list)


def _error(reason: str, field: str = "_enhancement") -> ExtractionError:
    return ExtractionError(
        field=field, reason=reason, strategies_attempted=[_ENHANCEMENT_STRATEGY]
    )


class EnhancementPipeline:
    """Stateless. Construct once with an injected completion client; run many."""

    def __init__(
        self,
        *,
        completion_client: CompletionClient | None,
        completion_model: str | None,
        enhancer_version: str,
    ) -> None:
        self._client = completion_client
        self._model = completion_model
        self._version = enhancer_version
        self._extractor = JsonPathExtractor()

    def run(
        self,
        *,
        version_fields: Mapping[str, Any],
        content: Mapping[str, str],
        config: EnhancementConfig,
    ) -> EnhancementResult:
        gaps = [f for f in config.fields if _is_blank(version_fields.get(f))]
        if not gaps:
            return EnhancementResult()
        if self._client is None or self._model is None:
            return EnhancementResult(errors=[_error("llm gateway not configured")])

        composed = EnhancementPromptBuilder().build(config.prompt_key, gaps, content)
        model = composed.model or self._model

        started = perf_counter()
        try:
            text = self._client.complete_text(
                model=model, prompt=composed.prompt,
                timeout_seconds=config.timeout_seconds,
            )
        except LLMGatewayError as err:
            log.warn("enhancement llm failed", prompt_key=config.prompt_key,
                     model=model, error_type=type(err).__name__)
            return EnhancementResult(errors=[_error(str(err))])
        elapsed_ms = round((perf_counter() - started) * 1000)

        parsed = parse_json_object(text or "")
        if parsed is None:
            log.warn("enhancement response not a json object",
                     prompt_key=config.prompt_key, model=model, latency_ms=elapsed_ms)
            return EnhancementResult(errors=[_error("response was not a JSON object")])

        return self._fill(gaps, parsed, config, model, elapsed_ms, composed.version)

    def _fill(
        self,
        gaps: list[str],
        parsed: dict[str, Any],
        config: EnhancementConfig,
        model: str,
        elapsed_ms: int,
        prompt_version: int,
    ) -> EnhancementResult:
        ctx = ExtractorContext(raw=parsed, envelope={"raw": parsed})
        source = f"llm:{config.prompt_key}@v{prompt_version}"
        updated: dict[str, Any] = {}
        meta: dict[str, dict[str, Any]] = {}
        errors: list[ExtractionError] = []

        for fld in gaps:
            res = self._extractor.extract(
                FieldStrategy(strategy="jsonpath", path=f"raw.{fld}"), ctx
            )
            if not res.found:
                continue
            value = ENHANCEMENT_FIELD_COERCERS[fld](res.raw_value)
            if value is None:
                if not _is_blank(res.raw_value):
                    errors.append(_error("enhancement value could not be coerced", fld))
                continue
            updated[fld] = value
            meta[fld] = {
                "strategy": _ENHANCEMENT_STRATEGY,
                "source_path": source,
                "raw_value": _shorten(res.raw_value),
                "processed_at": datetime.now(tz=timezone.utc).isoformat(),
            }

        log.info("enhancement complete", prompt_key=config.prompt_key, model=model,
                 latency_ms=elapsed_ms, gaps=len(gaps), filled=len(updated))
        return EnhancementResult(updated=updated, meta=meta, errors=errors)


__all__ = ["EnhancementPipeline", "EnhancementResult"]
```

- [ ] **Step 4: Export the new public names**

Modify `packages/normalization/src/jobfitengine_normalization/__init__.py` to add the config + enhancement exports:

```python
from .config import (
    EnhancementConfig,
    FieldMappingConfig,
    FieldStrategy,
    load_enhancement_configs,
    load_normalization_configs,
)
from .contracts import (
    NormalizedCompany,
    NormalizedJobVersion,
    NormalizedLanguage,
    NormalizedLocation,
)
from .enhancement.pipeline import EnhancementPipeline, EnhancementResult
from .pipeline import NormalizationPipeline

__all__ = [
    "EnhancementConfig", "FieldMappingConfig", "FieldStrategy",
    "load_enhancement_configs", "load_normalization_configs",
    "NormalizedCompany", "NormalizedJobVersion",
    "NormalizedLanguage", "NormalizedLocation",
    "NormalizationPipeline",
    "EnhancementPipeline", "EnhancementResult",
]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest packages/normalization/tests/test_enhancement_pipeline.py -v`
Expected: PASS (6 passed).

- [ ] **Step 6: Run the whole normalization + ai package suites (no regression)**

Run: `python -m pytest packages/normalization packages/ai -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/enhancement/pipeline.py \
        packages/normalization/src/jobfitengine_normalization/__init__.py \
        packages/normalization/tests/test_enhancement_pipeline.py
git commit -m "M15: EnhancementPipeline (single-call gap-fill via jsonpath + coerce)"
```

---

## Task 6: Portal config + docs

**Files:**
- Modify: `config/portals.example.yml`
- Modify: `config/portals.yml`
- Modify: `config/portals-yml-reference.md`
- Modify: `packages/normalization/README.md`
- Modify: `packages/ai/README.md`
- Test: `packages/normalization/tests/test_enhancement_config.py` (append a real-config test)

**Interfaces:**
- Consumes: `load_enhancement_configs` (Task 4); `load_normalization_configs` (existing).
- Produces: portal configs where the bulk of LLM-derived fields live under `enhancement:` and exactly one field (`category`) demonstrates the retained per-field `llm` strategy.

- [ ] **Step 1: Write the failing test (real example config)**

Append to `packages/normalization/tests/test_enhancement_config.py`:

```python
def test_example_config_has_enhancement_and_keeps_one_llm_field():
    from pathlib import Path
    from jobfitengine_normalization.config import load_normalization_configs

    here = Path(__file__).resolve()
    cfg_path = next(
        p / "config" / "portals.example.yml"
        for p in here.parents
        if (p / "config" / "portals.example.yml").exists()
    )

    enh = load_enhancement_configs(cfg_path)
    assert "lever-palantir" in enh
    assert "seniority" in enh["lever-palantir"].fields
    assert enh["lever-palantir"].prompt_key == "enhancement/default"

    # The retained per-field llm example: `category` still uses strategy llm.
    norm = load_normalization_configs(cfg_path)
    category_strategies = [s.strategy for s in norm["lever-palantir"].fields["category"]]
    assert "llm" in category_strategies
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest packages/normalization/tests/test_enhancement_config.py -k example_config -v`
Expected: FAIL (the example config has no `enhancement:` block yet; `lever-palantir` not in result).

- [ ] **Step 3: Edit `config/portals.example.yml` — lever-palantir portal**

Replace the per-field `llm` field block (currently lines ~83-140, from `employment_type:` through `skills_raw:`) so that: `employment_type` and `job_team` keep their non-LLM strategies (drop their `llm` fallback), `category` keeps a per-field `llm` strategy as the documented example, every other LLM field moves to a new `enhancement:` block. The portal's `normalization.fields` block becomes:

```yaml
        employment_type:
          - strategy: enum_mapping
            path: raw.commitment
            mapping:
              Full-time:  full_time
              Part-time:  part_time
              Contract:   contract
              Intern:     internship
              Internship: internship
        job_team:
          - strategy: jsonpath
            path: raw.team
        category:
          # Retained per-field `llm` example: a portal may keep a dedicated
          # per-field model (e.g. a future fine-tuned model). Filled here during
          # normalization => not a gap => skipped by the generic enhancement call.
          - strategy: llm
            prompt_key: normalization/category
```

Then add, as a sibling of `normalization:` for this portal (same indentation as `normalization:`):

```yaml
    enhancement:
      prompt_key: enhancement/default
      fields:
        - contract_term
        - seniority
        - remote_policy
        - work_from_anywhere
        - wfa_days_per_year
        - timezone_overlap_hours
        - relocation_offered
        - visa_sponsorship
        - salary_equity
        - salary_commission
        - experience_min_years
        - experience_max_years
        - education_min
        - language_of_listing
        - job_department
        - skills_raw
```

- [ ] **Step 4: Edit the remaining portals in `config/portals.example.yml`**

For every other portal that has `strategy: llm` field entries (e.g. `ashby-demo` and any `actiris-*` portal): remove those `llm` field entries from `normalization.fields`, and add an `enhancement:` block (sibling of `normalization:`) with `prompt_key: enhancement/default` and a `fields:` list containing exactly the field names that previously used `strategy: llm` on that portal. Use the field set already present on each portal — do not add fields a portal did not previously derive via LLM. Leave each portal's deterministic strategies (`jsonpath`, `enum_mapping`, etc.) unchanged.

Verify none remain except the single `category` example:

Run: `grep -n "strategy: llm" config/portals.example.yml`
Expected: exactly one match (the `category` field on `lever-palantir`).

- [ ] **Step 5: Apply the same edit to `config/portals.yml`**

Mirror the transformation in `config/portals.yml` (the active config) for each portal that uses `strategy: llm`: move LLM fields into an `enhancement:` block, optionally keeping `category` as the per-field `llm` example if present. Leave deterministic strategies unchanged.

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m pytest packages/normalization/tests/test_enhancement_config.py -v`
Expected: PASS (including the example-config test).

- [ ] **Step 7: Update docs**

In `config/portals-yml-reference.md`:
- Keep the existing `llm` strategy section; add a sentence that it is the **per-field** LLM path (one call per field, complementary to the bulk enhancement step) and is best reserved for a field that warrants a dedicated/fine-tuned model.
- Add a new `## enhancement block` section documenting: it is a sibling of `normalization:`; keys `prompt_key` (a scaffold prompt under `packages/ai/.../prompts/library/enhancement/`), optional `timeout_seconds`, and `fields` (a plain list of canonical field names); the JSON key equals the field name and is parsed via `jsonpath raw.<field>` then coerced; precedence — enhancement only fills fields left NULL after normalization, so a field produced by a per-field `llm` strategy is skipped.

In `packages/normalization/README.md`: add a short "Enhancement stage" subsection describing the post-normalization single-call gap-fill (`EnhancementPipeline`) and noting the per-field `llm` strategy is still supported.

In `packages/ai/README.md`: document `EnhancementPromptBuilder` and the `enhancement/` scaffold prompt convention (per-field instructions are drawn from `normalization/<field>` prompts).

- [ ] **Step 8: Commit**

```bash
git add config/portals.example.yml config/portals.yml config/portals-yml-reference.md \
        packages/normalization/README.md packages/ai/README.md \
        packages/normalization/tests/test_enhancement_config.py
git commit -m "M15: route bulk LLM fields to enhancement block; keep one per-field llm example; docs"
```

---

## Task 7: `EnhancerJob` model + migration (`apps/api`)

**Files:**
- Modify: `apps/api/app/models/ingestion.py`
- Create: `apps/api/alembic/versions/0009_enhancer_jobs.py`
- Test: `apps/api/tests/test_ingestion_models.py` (append)

**Interfaces:**
- Produces: `EnhancerJob` ORM model (`__tablename__ = "enhancer_jobs"`) with `id` (UUID PK), `job_version_id` (UUID FK→`job_versions.id`, unique), `status` (str, default `"queued"`), `attempts` (int, default 0), `last_error` (text, nullable), `enqueued_at`/`started_at`/`completed_at` (tz datetimes), index on `status`. Alembic revision `0009_enhancer_jobs` (down_revision `0008_company_ats_fields`).

- [ ] **Step 1: Write the failing test**

Append to `apps/api/tests/test_ingestion_models.py`:

```python
def test_enhancer_job_round_trips():
    import uuid
    from datetime import datetime, timezone

    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker

    from app.db.base import Base
    from app.models import canonical, ingestion as ing

    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    Local = sessionmaker(eng)
    with Local() as s:
        company = canonical.Company(name_canonical="acme", display_name="Acme")
        s.add(company)
        s.flush()
        job = canonical.Job(
            company_id=company.id, portal_uid=uuid.uuid4(), external_id="x",
            canonical_url="https://x", source_listing_ref_uid=uuid.uuid4(),
            first_seen_at=datetime.now(tz=timezone.utc),
            last_seen_at=datetime.now(tz=timezone.utc),
        )
        # NOTE: Job has FK constraints; for a pure model round-trip we only need
        # a JobVersion id, so insert a minimal version via the model directly.
        s.add(job)
        s.flush()
        version = canonical.JobVersion(
            job_id=job.id, content_hash="sha256:x", normalizer_version="0.1.0",
            normalized_at=datetime.now(tz=timezone.utc), title="T",
            description_markdown="", source_url="https://x",
            fingerprint_hash="fp", fingerprint_loose="fpl",
        )
        s.add(version)
        s.flush()

        s.add(ing.EnhancerJob(job_version_id=version.id))
        s.commit()

        row = s.scalars(select(ing.EnhancerJob)).one()
        assert row.status == "queued"
        assert row.attempts == 0
        assert row.job_version_id == version.id
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest apps/api/tests/test_ingestion_models.py -k enhancer_job -v`
Expected: FAIL with `AttributeError: module ... has no attribute 'EnhancerJob'`.

- [ ] **Step 3: Add the `EnhancerJob` model**

Append to `apps/api/app/models/ingestion.py` (after `NormalizerJob`). The imports it needs (`uuid`, `datetime`, `Mapped`, `mapped_column`, `Uuid`, `ForeignKey`, `String`, `Integer`, `Text`, `DateTime`, `Index`, `_utcnow`) are already present in this module:

```python
class EnhancerJob(Base):
    """Outbox row queued for the post-normalization LLM enhancement stage.

    Created when a new job version is persisted; consumed by the
    ``enhance_version`` task, which gap-fills missing canonical fields with a
    single LLM call and then creates the downstream ``DedupJob``. This makes the
    outbox chain ``normalizer_jobs -> enhancer_jobs -> dedup_jobs``.
    """

    __tablename__ = "enhancer_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("job_versions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="queued"
    )  # queued|in_progress|completed|failed|skipped
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    enqueued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("ix_enhancer_jobs_status", "status"),
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest apps/api/tests/test_ingestion_models.py -k enhancer_job -v`
Expected: PASS.

- [ ] **Step 5: Create the Alembic migration**

`apps/api/alembic/versions/0009_enhancer_jobs.py`:

```python
"""add enhancer_jobs outbox table

Revision ID: 0009_enhancer_jobs
Revises: 0008_company_ats_fields
Create Date: 2026-06-22 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009_enhancer_jobs"
down_revision: Union[str, None] = "0008_company_ats_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "enhancer_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_version_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="queued"
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("enqueued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["job_version_id"], ["job_versions.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("job_version_id", name="uq_enhancer_jobs_job_version_id"),
    )
    op.create_index("ix_enhancer_jobs_status", "enhancer_jobs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_enhancer_jobs_status", table_name="enhancer_jobs")
    op.drop_table("enhancer_jobs")
```

- [ ] **Step 6: Verify the migration chain is linear**

Run: `cd apps/api && python -m alembic heads`
Expected: a single head — `0009_enhancer_jobs (head)`.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/models/ingestion.py \
        apps/api/alembic/versions/0009_enhancer_jobs.py \
        apps/api/tests/test_ingestion_models.py
git commit -m "M15: EnhancerJob model + 0009 enhancer_jobs migration"
```

---

## Task 8: `enhance_version` task (`apps/api`)

**Files:**
- Create: `apps/api/app/workers/enhancement_tasks.py`
- Modify: `apps/api/app/workers/celery_app.py`
- Test: `apps/api/tests/test_enhancement_tasks.py`

**Interfaces:**
- Consumes: `EnhancementPipeline`/`EnhancementResult`, `EnhancementConfig`, `load_enhancement_configs` (Tasks 4–5); `LiteLLMCompletionClient` (gateway); `EnhancerJob` (Task 7); `canonical.JobVersion`, `canonical.Job`, `ing.IngestionPortal`; `cluster_models.DedupJob`, `DedupJobStatus`; `deduplicate_version` (dedup task); `settings`.
- Produces: `ENHANCER_VERSION` constant; `enhance_version_callable(*, job_version_id: str, session_factory=None, config_path=None, enhancer_version=ENHANCER_VERSION, enqueue_dedup: bool = True) -> None`; `enhance_version(job_version_id: str)` Celery task. On every terminal path it upserts a `DedupJob(PENDING)` for the version and enqueues `deduplicate_version`.

- [ ] **Step 1: Write the failing test**

`apps/api/tests/test_enhancement_tasks.py`:

```python
"""enhance_version: single-call gap-fill, then hand off to dedup."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from _support import configure_sqlite_savepoints

from app.db.base import Base
from app.models import canonical, cluster as cluster_models, ingestion as ing
from jobfitengine_deduplication.enums import DedupJobStatus
from jobfitengine_llm_gateway import DeterministicFakeCompletionClient


def _config_path() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "config" / "portals.example.yml"
        if candidate.exists():
            return candidate
    raise RuntimeError("config/portals.example.yml not found")


CONFIG_PATH = _config_path()


@pytest.fixture()
def session(tmp_path):
    eng = configure_sqlite_savepoints(create_engine(f"sqlite:///{tmp_path}/db.sqlite"))
    Base.metadata.create_all(eng)
    Local = sessionmaker(eng)
    yield Local
    eng.dispose()


def _seed_version(session_factory, *, portal_id: str, seniority=None) -> uuid.UUID:
    with session_factory() as s:
        company = canonical.Company(name_canonical="acme", display_name="Acme")
        s.add(company)
        s.flush()
        portal = ing.IngestionPortal(portal_id=portal_id, name=portal_id)
        s.add(portal)
        s.flush()
        job = canonical.Job(
            company_id=company.id, portal_uid=portal.id, external_id="x",
            canonical_url="https://x", source_listing_ref_uid=uuid.uuid4(),
            first_seen_at=datetime.now(tz=timezone.utc),
            last_seen_at=datetime.now(tz=timezone.utc),
        )
        s.add(job)
        s.flush()
        version = canonical.JobVersion(
            job_id=job.id, content_hash="sha256:x", normalizer_version="0.1.0",
            normalized_at=datetime.now(tz=timezone.utc),
            title="Senior Engineer", description_markdown="md",
            description_plain="Lead the backend team.", source_url="https://x",
            seniority=seniority, fingerprint_hash="fp", fingerprint_loose="fpl",
        )
        s.add(version)
        s.flush()
        s.add(ing.EnhancerJob(job_version_id=version.id))
        s.commit()
        return version.id


def test_fills_gap_and_enqueues_dedup(session, monkeypatch):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et, "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(
            default_response=json.dumps({"seniority": "senior"})
        ),
    )
    version_id = _seed_version(session, portal_id="lever-palantir")

    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path=CONFIG_PATH, enqueue_dedup=False,
    )

    with session() as s:
        v = s.get(canonical.JobVersion, version_id)
        assert v.seniority is not None and v.seniority.value == "senior"
        enh = s.scalars(select(ing.EnhancerJob)).one()
        assert enh.status == "completed"
        dj = s.scalars(select(cluster_models.DedupJob)).one()
        assert dj.status == DedupJobStatus.PENDING


def test_no_enhancement_config_skips_but_still_creates_dedup(session, monkeypatch):
    import app.workers.enhancement_tasks as et
    # portal not present in the example config -> no enhancement block.
    version_id = _seed_version(session, portal_id="portal-without-config")

    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path=CONFIG_PATH, enqueue_dedup=False,
    )

    with session() as s:
        enh = s.scalars(select(ing.EnhancerJob)).one()
        assert enh.status == "skipped"
        assert s.scalars(select(cluster_models.DedupJob)).one() is not None


def test_llm_failure_leaves_gap_null_but_still_dedups(session, monkeypatch):
    import app.workers.enhancement_tasks as et
    from jobfitengine_llm_gateway import CompletionError

    class _Boom(DeterministicFakeCompletionClient):
        def complete_text(self, **_kw):
            raise CompletionError("upstream down")

    monkeypatch.setattr(et, "_build_completion_client", lambda: _Boom())
    version_id = _seed_version(session, portal_id="lever-palantir")

    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path=CONFIG_PATH, enqueue_dedup=False,
    )

    with session() as s:
        v = s.get(canonical.JobVersion, version_id)
        assert v.seniority is None  # gap not filled
        enh = s.scalars(select(ing.EnhancerJob)).one()
        assert enh.status == "completed"  # non-fatal: enhancement failure != task failure
        assert s.scalars(select(cluster_models.DedupJob)).one() is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest apps/api/tests/test_enhancement_tasks.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.workers.enhancement_tasks'`.

- [ ] **Step 3: Implement the task module**

`apps/api/app/workers/enhancement_tasks.py`:

```python
"""Celery task for the post-normalization LLM enhancement stage.

Thin wrapper around ``enhance_version_callable``. Mirrors the lifecycle of
``normalize_listing_callable``: the task owns the session, commits lifecycle
bookkeeping before the work, and on every terminal path creates (or resets) the
downstream ``DedupJob`` and enqueues ``deduplicate_version`` — making the chain
``normalize -> enhance -> dedup``. An LLM/parse failure is non-fatal: gaps stay
NULL and the version still proceeds to dedup. A missing config FILE is a
permanent error (no autoretry); transient errors re-raise for Celery autoretry.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_session_factory
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.workers.celery_app import celery_app
from app.workers.dedup_tasks import deduplicate_version
from jobfitengine_deduplication.enums import DedupJobStatus
from jobfitengine_llm_gateway import LiteLLMCompletionClient
from jobfitengine_normalization import (
    EnhancementConfig,
    EnhancementPipeline,
    EnhancementResult,
    load_enhancement_configs,
)
from jobfitengine_shared.logging import get_logger

ENHANCER_VERSION = "0.1.0"

# Job-version columns the enhancement stage may write. Used to build the
# version_fields snapshot the pipeline reads for gap detection.
_CONTENT_FIELDS = ("title", "description_plain")


class EnhancementConfigError(Exception):
    """Permanent config error — won't fix itself, so don't autoretry."""


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _build_completion_client() -> LiteLLMCompletionClient:
    return LiteLLMCompletionClient(
        base_url=settings.litellm_base_url,
        api_key=settings.litellm_master_key,
        timeout_seconds=settings.llm_completion_timeout_seconds,
    )


def _run_enhancement(
    *, version: canonical.JobVersion, config: EnhancementConfig,
    enhancer_version: str,
) -> EnhancementResult:
    version_fields = {f: getattr(version, f) for f in config.fields}
    content = {f: getattr(version, f) or "" for f in _CONTENT_FIELDS}
    with _build_completion_client() as client:
        pipeline = EnhancementPipeline(
            completion_client=client,
            completion_model=settings.default_chat_model,
            enhancer_version=enhancer_version,
        )
        return pipeline.run(
            version_fields=version_fields, content=content, config=config
        )


def _apply_result(
    version: canonical.JobVersion, result: EnhancementResult, enhancer_version: str
) -> None:
    for field, value in result.updated.items():
        setattr(version, field, value)
    if result.meta or result.errors:
        meta = dict(version.extraction_metadata or {})
        meta.update(result.meta)
        meta["_meta"] = {**meta.get("_meta", {}), "enhancer_version": enhancer_version}
        version.extraction_metadata = meta
    if result.errors:
        version.extraction_errors = [
            *(version.extraction_errors or []),
            *[e.model_dump() for e in result.errors],
        ]
        version.partial = True


def _handoff_to_dedup(s: Session, version_id: uuid.UUID) -> None:
    """Create or reset the DedupJob(PENDING) outbox for this version."""
    outbox = s.execute(
        select(cluster_models.DedupJob).where(
            cluster_models.DedupJob.job_version_id == version_id
        )
    ).scalar_one_or_none()
    if outbox is None:
        s.add(
            cluster_models.DedupJob(
                job_version_id=version_id,
                status=DedupJobStatus.PENDING,
                enqueued_at=_utcnow(),
            )
        )
    else:
        outbox.status = DedupJobStatus.PENDING
        outbox.last_error = None
        outbox.processed_at = None
    s.flush()


def enhance_version_callable(
    *,
    job_version_id: str,
    session_factory: Callable[[], Session] | None = None,
    config_path: str | Path | None = None,
    enhancer_version: str = ENHANCER_VERSION,
    enqueue_dedup: bool = True,
) -> None:
    session_factory = session_factory or get_session_factory()
    config_path = Path(config_path or settings.portals_config_path)
    version_uid = uuid.UUID(job_version_id)

    with session_factory() as s:
        enh_job = s.scalars(
            select(ing.EnhancerJob).where(ing.EnhancerJob.job_version_id == version_uid)
        ).one()
        version = s.get(canonical.JobVersion, version_uid)
        job = s.get(canonical.Job, version.job_id)
        portal = s.get(ing.IngestionPortal, job.portal_uid)
        portal_id = portal.portal_id
        task_log = get_logger("normalization", portal_id)

        enh_job.status = "in_progress"
        enh_job.started_at = _utcnow()
        enh_job.attempts = (enh_job.attempts or 0) + 1
        enh_job.last_error = None
        enh_job.completed_at = None
        s.commit()

        try:
            configs = load_enhancement_configs(config_path)
            config = configs.get(portal_id)
            if config is None:
                enh_job.status = "skipped"
            else:
                result = _run_enhancement(
                    version=version, config=config, enhancer_version=enhancer_version
                )
                _apply_result(version, result, enhancer_version)
                enh_job.status = "completed"
                task_log.info(
                    "enhancement applied", job_version_id=job_version_id,
                    filled=len(result.updated), errors=len(result.errors),
                )
            _handoff_to_dedup(s, version_uid)
            enh_job.completed_at = _utcnow()
            s.commit()
        except FileNotFoundError as exc:
            s.rollback()
            enh_job.status = "failed"
            enh_job.last_error = str(exc)[:1000]
            enh_job.completed_at = _utcnow()
            s.commit()
            task_log.error("enhancement config file missing", job_version_id=job_version_id, exc=exc)
            raise EnhancementConfigError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            s.rollback()
            enh_job.status = "failed"
            enh_job.last_error = str(exc)[:1000]
            enh_job.completed_at = _utcnow()
            s.commit()
            task_log.error("enhancement failed", job_version_id=job_version_id, exc=exc)
            raise

    if enqueue_dedup:
        try:
            deduplicate_version.delay(job_version_id)
        except Exception:  # noqa: BLE001
            get_logger("normalization", "general").warn(
                "dedup enqueue failed; DedupJob outbox will be drained by retry scan",
                job_version_id=job_version_id,
            )


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.enhancement_tasks.enhance_version",
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def enhance_version(job_version_id: str) -> None:
    enhance_version_callable(job_version_id=job_version_id)
```

- [ ] **Step 4: Register the task in Celery**

In `apps/api/app/workers/celery_app.py`, add `"app.workers.enhancement_tasks"` to the `include=[...]` list, and add a route alongside the existing ones:

```python
    "app.workers.enhancement_tasks.enhance_version": {"queue": "enhancement"},
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest apps/api/tests/test_enhancement_tasks.py -v`
Expected: PASS (3 passed).

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/workers/enhancement_tasks.py \
        apps/api/app/workers/celery_app.py \
        apps/api/tests/test_enhancement_tasks.py
git commit -m "M15: enhance_version task (gap-fill, then hand off to dedup)"
```

---

## Task 9: Rewire the chain — persist + normalize worker (`apps/api`)

**Files:**
- Modify: `apps/api/app/services/normalization/service.py`
- Modify: `apps/api/app/workers/normalization_tasks.py`
- Test: `apps/api/tests/test_normalization_service.py` (append), `apps/api/tests/test_normalization_tasks.py` (append)

**Interfaces:**
- Consumes: `EnhancerJob` (Task 7); `enhance_version` task (Task 8).
- Produces: `NormalizationService.persist` now creates an `EnhancerJob(status="queued")` for a new version (no `DedupJob`), and the duplicate-content reset branch keys off `EnhancerJob.status == "failed"`. `normalize_listing_callable` enqueues `enhance_version` (param renamed `enqueue_enhance_task`). Net chain: `normalize -> enhance -> dedup`.

- [ ] **Step 1: Write the failing test (persist creates EnhancerJob)**

Append to `apps/api/tests/test_normalization_service.py`. It reuses the file's existing `session` fixture (which yields `(s, portal, listing, snapshot, norm_job)`) and the `_make_nv()` helper already defined there:

```python
def test_persist_creates_enhancer_job_not_dedup_job(session) -> None:
    from app.models import cluster as cluster_models

    s, portal, listing, snapshot, norm_job = session
    NormalizationService(s).persist(
        nv=_make_nv(), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id
    )

    # Downstream head is now an EnhancerJob; no DedupJob until enhancement runs.
    assert s.scalars(select(ing.EnhancerJob)).one() is not None
    assert s.scalars(select(cluster_models.DedupJob)).all() == []
```

> Implementer note: `test_normalization_service.py` has no existing `DedupJob` assertions, so nothing else in that file needs flipping.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest apps/api/tests/test_normalization_service.py -k enhancer_job -v`
Expected: FAIL (persist still creates a `DedupJob`, and `EnhancerJob` query returns no rows).

- [ ] **Step 3: Update `NormalizationService.persist`**

In `apps/api/app/services/normalization/service.py`:

Replace the `DedupJob` creation block (the `self._s.add(cluster_models.DedupJob(...))` after `self._s.add(version); self._s.flush()`) with:

```python
        self._s.add(
            ing.EnhancerJob(
                job_version_id=version.id,
                status="queued",
                enqueued_at=_utcnow(),
            )
        )
```

Replace the duplicate-content reset branch (the `if existing is not None:` block that selects a `DedupJob` and resets `FAILED -> PENDING`) with an `EnhancerJob`-keyed version:

```python
        if existing is not None:
            enh_job = self._s.execute(
                select(ing.EnhancerJob).where(
                    ing.EnhancerJob.job_version_id == existing.id
                )
            ).scalar_one_or_none()
            if enh_job is not None and enh_job.status == "failed":
                enh_job.status = "queued"
                enh_job.last_error = None
                enh_job.completed_at = None
                self._s.flush()
                self._logger_for(nv.portal_id).info(
                    "failed enhancer job reset to queued", portal_id=nv.portal_id,
                    external_id=nv.external_id, version_id=str(existing.id),
                )
                return existing
            self._logger_for(nv.portal_id).debug(
                "normalization skipped (duplicate)", portal_id=nv.portal_id,
                external_id=nv.external_id, content_hash=nv.content_hash,
            )
            return None
```

Remove the now-unused imports: drop `cluster as cluster_models` from the `from app.models import ...` line and delete `from jobfitengine_deduplication.enums import DedupJobStatus` (verify with `grep -n "cluster_models\|DedupJobStatus" apps/api/app/services/normalization/service.py` returning nothing after the edit).

- [ ] **Step 4: Run the persist test + existing service tests**

Run: `python -m pytest apps/api/tests/test_normalization_service.py -v`
Expected: PASS.

- [ ] **Step 5: Update `normalize_listing_callable` to enqueue enhancement**

In `apps/api/app/workers/normalization_tasks.py`:

- Replace the import `from app.workers.dedup_tasks import deduplicate_version` with `from app.workers.enhancement_tasks import enhance_version`.
- Rename the parameter `enqueue_dedup_task: bool = True` to `enqueue_enhance_task: bool = True`.
- Rename the local variable everywhere it appears: its initialization (`dedup_version_id: str | None = None`), its assignment inside the success branch (`dedup_version_id = str(version.id)` → `enhance_version_id = str(version.id)`), and the final enqueue block — changing `deduplicate_version.delay(dedup_version_id)` to:

```python
        if enhance_version_id is not None and enqueue_enhance_task:
            try:
                enhance_version.delay(enhance_version_id)
            except Exception:  # noqa: BLE001
                task_log.warn(
                    "enhance enqueue failed; EnhancerJob outbox will be drained by retry scan",
                    version_id=enhance_version_id,
                )
```

- [ ] **Step 6: Write the failing chain-ordering test**

Append to `apps/api/tests/test_normalization_tasks.py`:

```python
def test_normalize_enqueues_enhance_and_creates_enhancer_job(session, artifact_store):
    storage_key = _put_raw(artifact_store)
    norm_job_id, _ = _seed(session, storage_key=storage_key)

    normalize_listing_callable(
        normalizer_job_id=str(norm_job_id),
        session_factory=session,
        artifact_store=artifact_store,
        config_path=CONFIG_PATH,
        normalizer_version="0.1.0",
        enqueue_enhance_task=False,
    )

    with session() as s:
        from app.models import cluster as cluster_models
        # Downstream head is now an EnhancerJob, not a DedupJob.
        assert s.scalars(select(ing.EnhancerJob)).one() is not None
        assert s.scalars(select(cluster_models.DedupJob)).all() == []
```

> Implementer note: the other tests in this file call `normalize_listing_callable` without `enqueue_enhance_task`; they keep passing because the enqueue is wrapped in try/except. Confirm none reference the old `enqueue_dedup_task` keyword.

- [ ] **Step 7: Run the chain test + the full task suites**

Run: `python -m pytest apps/api/tests/test_normalization_tasks.py apps/api/tests/test_enhancement_tasks.py apps/api/tests/test_dedup_tasks.py -v`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add apps/api/app/services/normalization/service.py \
        apps/api/app/workers/normalization_tasks.py \
        apps/api/tests/test_normalization_service.py \
        apps/api/tests/test_normalization_tasks.py
git commit -m "M15: rewire normalize -> enhance -> dedup (EnhancerJob outbox)"
```

---

## Final verification

- [ ] **Step 1: Run the full suite in Docker**

Run: `make test`
Expected: all green. Pay attention to `apps/api/tests/test_package_decoupling.py` (the enhancement pipeline must only add allowed cross-package imports) and any golden/smoke normalization tests (unchanged behavior — the deterministic pipeline still runs `llm` per-field).

- [ ] **Step 2: Lint**

Run: `make lint`
Expected: clean (formatting + type checks).

- [ ] **Step 3: Confirm exactly one per-field `llm` remains in the example config**

Run: `grep -rn "strategy: llm" config/portals.example.yml`
Expected: a single match (`category` on `lever-palantir`).

---

## Self-Review notes (for the implementer)

- **Spec coverage:** Task 1 ↔ composer/scaffold; Task 2 ↔ `ENHANCEMENT_FIELD_COERCERS`; Task 3 ↔ tolerant JSON parse; Task 4 ↔ `EnhancementConfig`/loader; Task 5 ↔ `EnhancementPipeline` (jsonpath + coerce, gap-fill, never logs text); Task 6 ↔ config routing + per-field `llm` kept + docs; Task 7 ↔ `EnhancerJob` + migration; Task 8 ↔ `enhance_version` task (uniform run, no-op + failure both hand off to dedup); Task 9 ↔ `normalize -> enhance -> dedup` rewiring.
- **Per-field `llm` is retained** — the deterministic `NormalizationPipeline` and `extractors/llm.py` are untouched; only portal configs move the bulk of fields to the `enhancement:` block.
- **No new env vars** — the enhance worker reuses `litellm_*`, `default_chat_model`, `llm_completion_timeout_seconds`.
- **Security:** the pipeline and task log only `prompt_key`/model/latency/counts; Task 5 has an explicit `caplog` test that no description or value text is logged.
