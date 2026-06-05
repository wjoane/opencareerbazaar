# LLM gateway

Status: Completion surface implemented (M11). Embedding surface planned.

## Role

Centralize all chat, structured output, and embedding calls behind one internal interface so feature code never imports a provider SDK directly.

## Architecture

```text
Feature service
  -> CompletionClient (Protocol)
       -> LiteLLMCompletionClient  (HTTP POST /chat/completions via LiteLLM proxy)
            -> LiteLLM -> Ollama / vLLM / external provider
       OR  -> DeterministicFakeCompletionClient  (tests)
  -> CompletionResponse (Pydantic)
```

## Package

Lives in `packages/llm_gateway` (`jobfitengine-llm-gateway`). SQLAlchemy-free; depends only on `pydantic` and `httpx`. See [`packages/llm_gateway/README.md`](../../../packages/llm_gateway/README.md) for the full API reference.

Key modules:

- `clients/base.py` — `CompletionClient` Protocol (`complete`, `complete_text`).
- `clients/litellm.py` — `LiteLLMCompletionClient`. Per-call timeout, no internal retry, never logs prompt or response text.
- `clients/fake.py` — `DeterministicFakeCompletionClient`. Substring-routed canned replies for deterministic tests.
- `contracts.py` — `CompletionRequest`, `CompletionResponse`.
- `errors.py` — `LLMGatewayError`, `CompletionError`.

## Configuration

`LITELLM_BASE_URL`, `LITELLM_MASTER_KEY`, `LLM_COMPLETION_TIMEOUT_SECONDS` in `.env`. The caller passes the model alias; routing to Ollama, vLLM, or an external provider is decided by `infra/litellm/config.yaml`.

## Current callers

- `packages/normalization` — `LLMExtractor` renders a versioned prompt from `packages/ai`, resolves input vars from earlier-extracted fields, and calls `CompletionClient.complete_text`. The gateway is injected as an optional dependency; when unconfigured the strategy returns `found=False` and the pipeline falls through.

## Failure modes to handle

- Invalid input.
- External service timeout.
- Duplicate request.
- Partial workflow completion.
- Retry limit exceeded.
- Missing or stale data.

## Definition of done

- Unit tests cover the main behavior.
- Integration test exists if external storage is used.
- Public contracts are documented.
- Logs do not expose secrets or private resume content.
- Any AI output is validated before persistence.
