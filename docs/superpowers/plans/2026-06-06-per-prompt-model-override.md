# Per-Prompt Model Override + qwen3:4b Default — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an optional `model` field to `PromptTemplate` so individual prompt YAMLs can declare a model preference, resolve the effective model in `LLMExtractor` (prompt wins over pipeline default), register `ollama/qwen3:4b` in the LiteLLM config, and make it the system-wide default.

**Architecture:** `PromptTemplate` gains an optional `model: str | None` field; `LLMExtractor._build_prompt` returns it as the third element of its tuple; `extract` resolves `tmpl.model or self._model`. The infra config, env template, and API settings default all flip from `ollama/llama3.1` to `ollama/qwen3:4b`, while `llama3.1` remains registered in LiteLLM for environments that need it.

**Tech Stack:** Python 3.12, Pydantic v2, pytest, PyYAML, Docker Compose (LiteLLM proxy), pydantic-settings.

---

## File map

| Action | Path | Responsibility |
|---|---|---|
| Modify | `packages/ai/src/jobfitengine_ai/prompts/model.py` | Add `model` field to `PromptTemplate` |
| Modify | `packages/ai/tests/test_prompt_model.py` | Tests for `model` field |
| Modify | `packages/normalization/src/jobfitengine_normalization/extractors/llm.py` | Resolve effective model per call |
| Modify | `packages/normalization/tests/test_extractor_llm.py` | Tests for model resolution logic |
| Modify | `infra/litellm/config.yaml` | Register `ollama/qwen3:4b` |
| Modify | `apps/api/app/core/config.py` | New default for `default_chat_model` |
| Modify | `.env-example` | `DEFAULT_CHAT_MODEL=ollama/qwen3:4b` |
| Modify | `apps/api/tests/test_settings_llm.py` | Update default model assertion |

---

## Task 1: `PromptTemplate.model` field

**Files:**
- Modify: `packages/ai/src/jobfitengine_ai/prompts/model.py`
- Test: `packages/ai/tests/test_prompt_model.py`

- [ ] **Step 1: Write failing tests**

Append to `packages/ai/tests/test_prompt_model.py`:

```python
def test_model_defaults_to_none():
    tmpl = PromptTemplate(
        key="t/x",
        version=1,
        description="d",
        input_vars=("extracted.description_plain",),
        template="Answer using {extracted.description_plain}",
    )
    assert tmpl.model is None


def test_model_field_parses_when_set():
    tmpl = PromptTemplate(
        key="t/x",
        version=1,
        description="d",
        input_vars=("extracted.description_plain",),
        template="Answer using {extracted.description_plain}",
        model="ollama/qwen3:4b",
    )
    assert tmpl.model == "ollama/qwen3:4b"
```

- [ ] **Step 2: Run tests to confirm they fail**

```bash
make test-ai
```

Expected: `AttributeError: 'PromptTemplate' object has no attribute 'model'` (or similar Pydantic validation error).

- [ ] **Step 3: Add `model` field to `PromptTemplate`**

In `packages/ai/src/jobfitengine_ai/prompts/model.py`, add the field after `refusal_output`:

```python
class PromptTemplate(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    version: int
    description: str
    input_vars: tuple[str, ...]
    allowed_outputs: tuple[str, ...] | None = None
    refusal_output: str | None = None
    model: str | None = None
    template: str
```

`PromptTemplate` has no `extra="forbid"`, so all existing YAML files without `model:` validate with `model=None` — no YAML changes needed.

- [ ] **Step 4: Run tests to confirm they pass**

```bash
make test-ai
```

Expected: all tests pass, including the two new ones.

- [ ] **Step 5: Commit**

```bash
git add packages/ai/src/jobfitengine_ai/prompts/model.py \
        packages/ai/tests/test_prompt_model.py
git commit -m "feat(ai): add optional model field to PromptTemplate"
```

---

## Task 2: `LLMExtractor` model resolution

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/llm.py`
- Test: `packages/normalization/tests/test_extractor_llm.py`

- [ ] **Step 1: Write failing tests**

Add the following imports and tests to `packages/normalization/tests/test_extractor_llm.py`.

Add to the import block at the top:
```python
from jobfitengine_ai.prompts.model import PromptTemplate
import jobfitengine_normalization.extractors.llm as _llm_mod
```

Append the three new test functions:

```python
def _fake_tmpl(*, model: str | None = None) -> PromptTemplate:
    return PromptTemplate(
        key="normalization/work_from_anywhere",
        version=2,
        description="d",
        input_vars=("extracted.description_plain",),
        template="classify: {extracted.description_plain}",
        model=model,
    )


def test_prompt_model_override_takes_precedence(monkeypatch):
    monkeypatch.setattr(_llm_mod, "get_prompt", lambda _key: _fake_tmpl(model="prompt-model"))
    client = DeterministicFakeCompletionClient(default_response="unlimited")
    LLMExtractor(client, "pipeline-model").extract(_spec(), _ctx("some text"))
    assert client.calls[0][0] == "prompt-model"


def test_pipeline_default_used_when_prompt_has_no_model(monkeypatch):
    monkeypatch.setattr(_llm_mod, "get_prompt", lambda _key: _fake_tmpl(model=None))
    client = DeterministicFakeCompletionClient(default_response="unlimited")
    LLMExtractor(client, "pipeline-model").extract(_spec(), _ctx("some text"))
    assert client.calls[0][0] == "pipeline-model"


def test_no_effective_model_falls_through(monkeypatch):
    monkeypatch.setattr(_llm_mod, "get_prompt", lambda _key: _fake_tmpl(model=None))
    client = DeterministicFakeCompletionClient(default_response="unlimited")
    res = LLMExtractor(client, None).extract(_spec(), _ctx("some text"))
    assert res.found is False
    assert "model" in (res.error or "").lower()
```

- [ ] **Step 2: Run tests to confirm they fail**

```bash
make test-normalization
```

Expected: the three new tests fail — the extractor currently ignores `tmpl.model` and the `client=None` guard fires before model resolution.

- [ ] **Step 3: Update `LLMExtractor`**

Replace the full contents of `packages/normalization/src/jobfitengine_normalization/extractors/llm.py` with:

```python
"""LLM extractor: render a versioned prompt and call the completion gateway.

Returns ``found=False`` (fall through to the next strategy, never raises) when
the gateway is not configured, the prompt is missing/unknown, a declared input
variable is blank, the gateway errors, or the response is blank. Never logs the
prompt or the response text (they may contain sensitive content).
"""

from __future__ import annotations

from time import perf_counter
from typing import Any

from jobfitengine_ai.prompts import PromptError, get_prompt
from jobfitengine_llm_gateway import CompletionClient, LLMGatewayError
from jobfitengine_shared.logging import get_logger

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext, _resolve_path

log = get_logger("normalization", "general")


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


class LLMExtractor:
    name = "llm"

    def __init__(
        self, completion_client: CompletionClient | None = None, model: str | None = None
    ) -> None:
        self._client = completion_client
        self._model = model

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if self._client is None:
            return ExtractionResult(
                found=False, strategy=self.name, error="llm gateway not configured"
            )
        client = self._client

        prepared = self._build_prompt(spec, ctx)
        if isinstance(prepared, ExtractionResult):
            return prepared
        prompt, version, model_override = prepared
        model = model_override or self._model
        if model is None:
            return ExtractionResult(
                found=False, strategy=self.name, error="no model configured"
            )

        started = perf_counter()
        try:
            text = client.complete_text(
                model=model, prompt=prompt, timeout_seconds=spec.timeout_seconds
            )
        except LLMGatewayError as err:
            log.warn(
                "llm extraction failed", prompt_key=spec.prompt_key,
                model=model, error_type=type(err).__name__,
            )
            return ExtractionResult(found=False, strategy=self.name, error=str(err))
        elapsed_ms = round((perf_counter() - started) * 1000)

        text = (text or "").strip()
        if not text:
            log.debug(
                "llm extraction empty", prompt_key=spec.prompt_key,
                model=model, latency_ms=elapsed_ms,
            )
            return ExtractionResult(
                found=False, strategy=self.name, source_path=f"llm:{spec.prompt_key}"
            )
        log.debug(
            "llm extraction ok", prompt_key=spec.prompt_key,
            model=model, latency_ms=elapsed_ms,
        )
        return ExtractionResult(
            found=True, raw_value=text, strategy=self.name,
            source_path=f"llm:{spec.prompt_key}@v{version}",
        )

    def _build_prompt(
        self, spec: FieldStrategy, ctx: ExtractorContext
    ) -> tuple[str, int, str | None] | ExtractionResult:
        """Render the versioned prompt, or return a fall-through result.

        Returns ``(rendered_prompt, prompt_version, model_override)`` on success,
        where ``model_override`` is ``None`` when the prompt has no model preference.
        Returns ``ExtractionResult(found=False)`` when the strategy lacks a
        ``prompt_key``, the prompt is unknown, or a declared input variable
        resolves blank.
        """
        if not spec.prompt_key:
            return ExtractionResult(
                found=False, strategy=self.name, error="llm strategy requires 'prompt_key'"
            )
        try:
            tmpl = get_prompt(spec.prompt_key)
        except PromptError as err:
            return ExtractionResult(found=False, strategy=self.name, error=str(err))

        values: dict[str, str] = {}
        for var in tmpl.input_vars:
            resolved = _resolve_path(var, ctx)
            if _is_blank(resolved):
                return ExtractionResult(
                    found=False, strategy=self.name, source_path=var,
                    error=f"llm input {var!r} is blank",
                )
            values[var] = str(resolved)
        return tmpl.render(values), tmpl.version, tmpl.model
```

- [ ] **Step 4: Run tests to confirm they pass**

```bash
make test-normalization
```

Expected: all tests pass, including the three new ones and all pre-existing extractor and pipeline tests.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/llm.py \
        packages/normalization/tests/test_extractor_llm.py
git commit -m "feat(normalization): resolve effective model from prompt override or pipeline default"
```

---

## Task 3: Infra config + environment defaults

**Files:**
- Modify: `infra/litellm/config.yaml`
- Modify: `apps/api/app/core/config.py`
- Modify: `.env-example`
- Modify: `apps/api/tests/test_settings_llm.py`

- [ ] **Step 1: Register `qwen3:4b` in the LiteLLM config**

Replace `infra/litellm/config.yaml` with:

```yaml
model_list:
  - model_name: ollama/llama3.1
    litellm_params:
      model: ollama/llama3.1
      api_base: ${OLLAMA_BASE_URL}

  - model_name: ollama/qwen3:4b
    litellm_params:
      model: ollama/qwen3:4b
      api_base: ${OLLAMA_BASE_URL}

  - model_name: vllm/local
    litellm_params:
      model: openai/${VLLM_MODEL}
      api_base: ${VLLM_BASE_URL}
      api_key: dummy

general_settings:
  master_key: ${LITELLM_MASTER_KEY}
```

Both Ollama models stay registered; switching is a one-line `.env` change.

- [ ] **Step 2: Update the `default_chat_model` code default**

In `apps/api/app/core/config.py`, change line 69:

```python
default_chat_model: str = "ollama/qwen3:4b"
```

- [ ] **Step 3: Update `.env-example`**

In `.env-example`, change the `DEFAULT_CHAT_MODEL` line:

```
DEFAULT_CHAT_MODEL=ollama/qwen3:4b
```

- [ ] **Step 4: Update the settings test**

In `apps/api/tests/test_settings_llm.py`, update the assertion:

```python
def test_llm_settings_defaults(monkeypatch):
    for var in [
        "LITELLM_BASE_URL", "LITELLM_MASTER_KEY",
        "DEFAULT_CHAT_MODEL", "LLM_COMPLETION_TIMEOUT_SECONDS",
    ]:
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert s.litellm_base_url == "http://litellm:4000"
    assert s.default_chat_model == "ollama/qwen3:4b"
    assert s.llm_completion_timeout_seconds == 30.0
    assert s.litellm_master_key is None
```

- [ ] **Step 5: Run API tests**

```bash
make test-api
```

Expected: all tests pass including the updated `test_llm_settings_defaults`.

- [ ] **Step 6: Commit**

```bash
git add infra/litellm/config.yaml \
        apps/api/app/core/config.py \
        .env-example \
        apps/api/tests/test_settings_llm.py
git commit -m "feat(infra): register ollama/qwen3:4b and set it as the default chat model"
```

---

## Final verification

- [ ] **Run the full test suite**

```bash
make test
```

Expected: all tests pass across API, packages (ai, normalization, llm_gateway, etc.).
