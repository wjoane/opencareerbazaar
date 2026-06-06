# Per-prompt model override + qwen3:4b default

**Date:** 2026-06-06  
**Status:** Approved

---

## Context

The LLM extractor, gateway, and normalization pipeline wiring shipped in M11. The pipeline accepts a `completion_client` and a `completion_model` at construction time; the same model is used for every prompt call. The goal of this change is to make `qwen3:4b` the default chat model and to allow individual prompt YAML files to declare a model override so prompts can be tuned to specific models independently of the global default.

---

## Architecture

### Resolution order

```
prompt YAML  model:  →  pipeline default (DEFAULT_CHAT_MODEL env var)
     │                          │
   non-None                   None
     │                          │
  used directly          global default used
```

When a prompt YAML sets `model: ollama/qwen3:4b`, that value is used regardless of the pipeline default. When the field is absent (or `null`), the extractor falls back to the `completion_model` the pipeline was constructed with.

### Components touched

| Layer | File | Change |
|---|---|---|
| Prompt contract | `packages/ai/.../prompts/model.py` | Add `model: str \| None = None` to `PromptTemplate` |
| LLM extractor | `packages/normalization/.../extractors/llm.py` | Resolve effective model from `tmpl.model or self._model`; extend `_build_prompt` return tuple |
| LiteLLM routing | `infra/litellm/config.yaml` | Register `ollama/qwen3:4b` entry |
| API settings | `apps/api/app/core/config.py` | Change `default_chat_model` default to `"ollama/qwen3:4b"` |
| Env template | `.env-example` | `DEFAULT_CHAT_MODEL=ollama/qwen3:4b` |
| Tests | `test_prompt_model.py`, `test_extractor_llm.py`, `test_settings_llm.py` | New tests + updated assertion |

---

## Detailed design

### 1. `PromptTemplate` — add optional `model` field

```python
class PromptTemplate(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    version: int
    description: str
    input_vars: tuple[str, ...]
    allowed_outputs: tuple[str, ...] | None = None
    refusal_output: str | None = None
    model: str | None = None   # None → caller supplies the model
    template: str
```

- `None` means "no opinion; use the pipeline default."
- `PromptTemplate` has no `extra="forbid"`, so all existing YAMLs without the field validate with `model=None` — no migration required.

### 2. `LLMExtractor` — resolve effective model per call

`_build_prompt` signature change:

```python
def _build_prompt(
    self, spec: FieldStrategy, ctx: ExtractorContext
) -> tuple[str, int, str | None] | ExtractionResult:
    ...
    return tmpl.render(values), tmpl.version, tmpl.model
```

`extract` resolution:

```python
prompt, version, model_override = prepared
model = model_override or self._model
```

`model` is then passed to `complete_text` and appears in log context (`model=model`). No other changes to the extractor logic.

**Edge case:** if both `tmpl.model` and `self._model` are `None` the extractor already returns `found=False` from the `self._client is None or self._model is None` guard. That guard must be updated to check the effective model after resolution, not just `self._model`. Specifically: if `self._client is None` → fall through. The model check becomes `effective_model = tmpl.model or self._model` after prompt resolution; if that is `None` → fall through.

Actually, the guard runs before prompt resolution. The cleanest fix: keep the early guard on `self._client` only (`if self._client is None`), and resolve the model after the prompt is built, falling through if the effective model is still `None`.

### 3. `infra/litellm/config.yaml` — register qwen3:4b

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

Both Ollama models remain registered so `DEFAULT_CHAT_MODEL` can switch between them per environment without a config rebuild.

### 4. `apps/api/app/core/config.py`

```python
default_chat_model: str = "ollama/qwen3:4b"
```

### 5. `.env-example`

```
DEFAULT_CHAT_MODEL=ollama/qwen3:4b
```

### 6. Prompt YAMLs

No changes required to existing files. The optional `model` field may be added to any YAML in `packages/ai/.../prompts/library/normalization/` when a prompt is tuned for a specific model:

```yaml
key: normalization/remote_policy
version: 1
model: ollama/qwen3:4b   # optional; omit to use pipeline default
...
```

---

## Testing

### `packages/ai/tests/test_prompt_model.py`

- `model` field defaults to `None` when not present in YAML/constructor.
- `model` parses correctly when set to a non-empty string.

### `packages/normalization/tests/test_extractor_llm.py`

- Prompt-level model override is passed to `complete_text` and overrides the pipeline default (assert via `client.calls[0][0]`).
- When prompt has no model override, pipeline default is used.
- When both prompt model and pipeline default are `None` but client is present, extractor falls through with `found=False`.

### `apps/api/tests/test_settings_llm.py`

- Update `assert s.default_chat_model == "ollama/qwen3:4b"`.

---

## Non-goals

- No per-portal or `FieldStrategy`-level model override (can be added later if needed).
- No changes to prompt YAML `version` fields — `model` is execution metadata, not prompt content.
- No Ollama model pull automation; `qwen3:4b` must be pulled manually or via Compose init container.
