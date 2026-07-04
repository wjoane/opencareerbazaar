# LLM gateway

Centralises model calls behind one internal interface so feature code never
imports a provider SDK directly. SQLAlchemy-free; depends only on `pydantic`
and `httpx`.

## Completion surface (M11)

```text
Feature service
  -> CompletionClient (Protocol)
       -> LiteLLMCompletionClient (HTTP POST /chat/completions)
            -> LiteLLM proxy -> Ollama / vLLM / external provider
       OR  -> DeterministicFakeCompletionClient (tests)
  -> CompletionResponse (Pydantic)
```

- `clients/base.py` — `CompletionClient` Protocol (`complete`, `complete_text`).
- `clients/litellm.py` — `LiteLLMCompletionClient`. Per-call timeout, no internal
  retry, never logs prompt/response text.
- `clients/fake.py` — `DeterministicFakeCompletionClient`. Substring-routed canned
  replies; records `(model, prompt_length)` only.
- `contracts.py` — `CompletionRequest`, `CompletionResponse`.
- `errors.py` — `LLMGatewayError`, `CompletionError` (with `provider_status` /
  `provider_detail`).

## Configuration

The client is constructed from `Settings`: `litellm_base_url`,
`litellm_master_key`, `llm_completion_timeout_seconds`; the caller passes the
model alias (e.g. `ollama/llama3.1` via `default_chat_model`). "Local vs remote"
is decided by the LiteLLM proxy routing in `infra/litellm/config.yaml`.

## Guidance

- Keep this package SQLAlchemy-free and HTTP-only via httpx.
- Validate every request/response with Pydantic.
- Do not log request prompts or responses — they may include private content.
- Inject transports via DI (the client accepts an `httpx.BaseTransport` for tests).

The embedding surface (M4) is planned to share this package and the
`LLMGatewayError` base.

## Current callers

- `packages/normalization` — the per-field `llm` extractor strategy renders a
  versioned prompt from `packages/ai` and calls `CompletionClient.complete_text`.
  The gateway is injected as an optional dependency; when unconfigured the
  strategy returns `found=False` and the pipeline falls through.
- `packages/enhancement` — the post-dedup cluster gap-fill makes one
  completion call per merged cluster (M21).
- `apps/api` workers construct the `LiteLLMCompletionClient` from settings
  (`normalization_tasks`, `enhancement_tasks`).
