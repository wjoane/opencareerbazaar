# LLM Completion Extractor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a prompt→string LLM completion gateway, a versioned-prompt package, a real `llm` normalization extractor that uses them, and wire every modeled `job_versions` canonical field through the normalization pipeline.

**Architecture:** Strict downward layering — `normalization` (domain) depends on `jobfitengine_ai.prompts` (prompt artifacts) and `jobfitengine_llm_gateway` (transport). The gateway calls the LiteLLM proxy already in Compose (routes to Ollama / vLLM / external by model alias). The completion client is injected at the worker; the pipeline accepts it as an **optional** argument so existing tests are untouched.

**Tech Stack:** Python 3.12, Pydantic v2, httpx, PyYAML, pytest, setuptools (src-layout packages), LiteLLM proxy + Ollama (existing Compose services).

**Spec:** `docs/superpowers/specs/2026-06-05-llm-extractor-design.md`

---

## Conventions (read once)

**Prerequisite:** the dev stack is running: `make dev-up`. All tests run inside the `api` container; `./packages` is volume-mounted to `/packages`, and packages are installed editable, so source edits are picked up live.

Shorthand used in commands below:

```bash
DC="docker compose -f docker-compose.yml -f docker-compose.dev.yml"
```

- Run one package's tests: `$DC exec -w /packages/<pkg> api python -m pytest <path> -v`
- Run an api-app test: `$DC exec api pytest <path> -v`
- Install a package editable in the running container: `$DC exec api pip install -e /packages/<pkg>`

**Commit discipline:** one commit per task (TDD: red → green → commit). Commit messages use the `M11(<area>): ...` prefix. Branch is already `feature/M11-implement-llm-extractor`.

**Phase independence:** Phases 1, 2, 3 are independent. Phase 4 depends on 1 + 2 and exercises 3. Implement in order 1 → 2 → 3 → 4.

---

## Phase 1 — Completion gateway (`packages/llm_gateway`)

### Task 1: Bootstrap the gateway package

**Files:**
- Create: `packages/llm_gateway/pyproject.toml`
- Create: `packages/llm_gateway/src/jobfitengine_llm_gateway/__init__.py`
- Create: `packages/llm_gateway/src/jobfitengine_llm_gateway/clients/__init__.py`
- Create: `packages/llm_gateway/tests/__init__.py`
- Create: `packages/llm_gateway/tests/test_smoke.py`
- Modify: `apps/api/Dockerfile` (add editable install)
- Modify: `Makefile` (`.PHONY`, `test-packages`, `lint-packages`, new targets)

- [ ] **Step 1: Create `packages/llm_gateway/pyproject.toml`**

```toml
[project]
name = "jobfitengine-llm-gateway"
version = "0.1.0"
description = "Internal LLM gateway: completion + (future) embedding clients behind one interface, via the LiteLLM proxy"
requires-python = ">=3.12"
dependencies = [
  "pydantic>=2.8.0",
  "httpx>=0.27.0",
]

[project.optional-dependencies]
dev = [
  "pytest>=8.3.0",
  "ruff>=0.6.0",
  "mypy>=1.11.0",
  "pylint>=3.2.0",
  "vulture>=2.11",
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
include = ["jobfitengine_llm_gateway*"]
```

- [ ] **Step 2: Create the package `__init__` files**

`packages/llm_gateway/src/jobfitengine_llm_gateway/__init__.py`:

```python
"""Internal LLM gateway abstraction for jobfitengine (completion surface)."""

from __future__ import annotations
```

`packages/llm_gateway/src/jobfitengine_llm_gateway/clients/__init__.py`:

```python
from __future__ import annotations
```

`packages/llm_gateway/tests/__init__.py`:

```python
```

- [ ] **Step 3: Write the smoke test**

`packages/llm_gateway/tests/test_smoke.py`:

```python
def test_package_imports():
    import jobfitengine_llm_gateway  # noqa: F401
```

- [ ] **Step 4: Install the package editable in the container**

Run: `$DC exec api pip install -e /packages/llm_gateway`
Expected: ends with `Successfully installed jobfitengine-llm-gateway-0.1.0`

- [ ] **Step 5: Run the smoke test (verify it passes)**

Run: `$DC exec -w /packages/llm_gateway api python -m pytest tests/test_smoke.py -v`
Expected: PASS

- [ ] **Step 6: Wire the Dockerfile so fresh builds include the package**

In `apps/api/Dockerfile`, the install block (around lines 38-43) currently reads:

```dockerfile
RUN pip install --upgrade pip \
    && pip install -e /packages/shared \
    && pip install -e .[dev] \
    && pip install -e /packages/ingestion[s3,playwright] \
    && pip install -e /packages/normalization \
    && pip install -e /packages/deduplication \
```

Insert the gateway install **after `shared`** (so it is available before `normalization`, which will depend on it in Phase 4):

```dockerfile
RUN pip install --upgrade pip \
    && pip install -e /packages/shared \
    && pip install -e /packages/llm_gateway \
    && pip install -e .[dev] \
    && pip install -e /packages/ingestion[s3,playwright] \
    && pip install -e /packages/normalization \
    && pip install -e /packages/deduplication \
```

- [ ] **Step 7: Add Make targets**

In `Makefile`, add `test-llm-gateway lint-llm-gateway` to the `.PHONY` line. Change:

```makefile
test-packages: test-shared test-ingestion test-normalization test-deduplication
```
to:
```makefile
test-packages: test-shared test-llm-gateway test-ingestion test-normalization test-deduplication
```

Add this target next to `test-shared`:

```makefile
test-llm-gateway:
	$(_dev_cmd) exec -w /packages/llm_gateway api python -m pytest
```

Change:
```makefile
lint-packages: lint-shared lint-ingestion lint-normalization lint-deduplication
```
to:
```makefile
lint-packages: lint-shared lint-llm-gateway lint-ingestion lint-normalization lint-deduplication
```

Add this target:

```makefile
lint-llm-gateway:
	$(_dev_cmd) exec -w /packages/llm_gateway api ruff check .
	$(_dev_cmd) exec -w /packages/llm_gateway api python -m pylint src/jobfitengine_llm_gateway tests
```

- [ ] **Step 8: Commit**

```bash
git add packages/llm_gateway apps/api/Dockerfile Makefile
git commit -m "M11(llm-gateway): bootstrap completion gateway package"
```

---

### Task 2: Errors and contracts

**Files:**
- Create: `packages/llm_gateway/src/jobfitengine_llm_gateway/errors.py`
- Create: `packages/llm_gateway/src/jobfitengine_llm_gateway/contracts.py`
- Test: `packages/llm_gateway/tests/test_contracts.py`

- [ ] **Step 1: Write the failing test**

`packages/llm_gateway/tests/test_contracts.py`:

```python
import pytest
from pydantic import ValidationError

from jobfitengine_llm_gateway.contracts import CompletionRequest, CompletionResponse
from jobfitengine_llm_gateway.errors import CompletionError, LLMGatewayError


def test_completion_request_requires_nonempty_model_and_prompt():
    req = CompletionRequest(model="m", prompt="hello")
    assert req.model == "m"
    assert req.prompt == "hello"
    with pytest.raises(ValidationError):
        CompletionRequest(model="", prompt="hello")
    with pytest.raises(ValidationError):
        CompletionRequest(model="m", prompt="")


def test_completion_request_is_frozen():
    req = CompletionRequest(model="m", prompt="p")
    with pytest.raises(ValidationError):
        req.model = "other"


def test_completion_response_carries_text():
    resp = CompletionResponse(model="m", text="answer", finish_reason="stop")
    assert resp.text == "answer"


def test_error_hierarchy_and_provider_fields():
    err = CompletionError("boom", provider_status=503, provider_detail="busy")
    assert isinstance(err, LLMGatewayError)
    assert err.provider_status == 503
    assert err.provider_detail == "busy"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$DC exec -w /packages/llm_gateway api python -m pytest tests/test_contracts.py -v`
Expected: FAIL with `ModuleNotFoundError: ... contracts`

- [ ] **Step 3: Write `errors.py`**

```python
"""Typed exception hierarchy for the LLM gateway."""

from __future__ import annotations


class LLMGatewayError(Exception):
    """Base class for all gateway exceptions."""

    def __init__(
        self,
        message: str,
        *,
        provider_status: int | None = None,
        provider_detail: str | None = None,
    ) -> None:
        super().__init__(message)
        self.provider_status = provider_status
        self.provider_detail = provider_detail


class CompletionError(LLMGatewayError):
    """Raised when a completion call fails to produce usable text."""


__all__ = ["CompletionError", "LLMGatewayError"]
```

- [ ] **Step 4: Write `contracts.py`**

```python
"""Pydantic contracts for the LLM gateway completion surface."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class CompletionRequest(BaseModel):
    """One chat-completion call. The gateway wraps ``prompt`` as a single user message."""

    model_config = ConfigDict(frozen=True)

    model: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0.0)
    max_tokens: int | None = Field(default=None, gt=0)


class CompletionResponse(BaseModel):
    """The text of the first choice plus its finish reason."""

    model_config = ConfigDict(frozen=True)

    model: str
    text: str
    finish_reason: str | None = None


__all__ = ["CompletionRequest", "CompletionResponse"]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `$DC exec -w /packages/llm_gateway api python -m pytest tests/test_contracts.py -v`
Expected: PASS (4 passed)

- [ ] **Step 6: Commit**

```bash
git add packages/llm_gateway
git commit -m "M11(llm-gateway): completion contracts + error hierarchy"
```

---

### Task 3: `CompletionClient` Protocol + deterministic fake

**Files:**
- Create: `packages/llm_gateway/src/jobfitengine_llm_gateway/clients/base.py`
- Create: `packages/llm_gateway/src/jobfitengine_llm_gateway/clients/fake.py`
- Test: `packages/llm_gateway/tests/test_fake_client.py`

- [ ] **Step 1: Write the failing test**

`packages/llm_gateway/tests/test_fake_client.py`:

```python
import pytest

from jobfitengine_llm_gateway.clients.base import CompletionClient
from jobfitengine_llm_gateway.clients.fake import DeterministicFakeCompletionClient
from jobfitengine_llm_gateway.contracts import CompletionRequest
from jobfitengine_llm_gateway.errors import CompletionError


def test_fake_satisfies_protocol():
    fake = DeterministicFakeCompletionClient(default_response="x")
    assert isinstance(fake, CompletionClient)


def test_substring_match_then_default():
    fake = DeterministicFakeCompletionClient(
        default_response="Can not tell",
        responses={"work from anywhere": "Yes unrestricted"},
    )
    assert fake.complete_text(model="m", prompt="...allows work from anywhere?") == "Yes unrestricted"
    assert fake.complete_text(model="m", prompt="unrelated") == "Can not tell"


def test_complete_returns_response_object():
    fake = DeterministicFakeCompletionClient(default_response="hi")
    out = fake.complete(CompletionRequest(model="m", prompt="p"))
    assert out.text == "hi"
    assert out.model == "m"


def test_empty_prompt_raises():
    fake = DeterministicFakeCompletionClient(default_response="x")
    with pytest.raises(CompletionError):
        fake.complete_text(model="m", prompt="")


def test_calls_recorded_without_prompt_text():
    fake = DeterministicFakeCompletionClient(default_response="x")
    fake.complete_text(model="m", prompt="secret description")
    assert fake.calls == [("m", len("secret description"))]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$DC exec -w /packages/llm_gateway api python -m pytest tests/test_fake_client.py -v`
Expected: FAIL with `ModuleNotFoundError: ... clients.base`

- [ ] **Step 3: Write `clients/base.py`**

```python
"""Protocol every completion backend implements."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..contracts import CompletionRequest, CompletionResponse


@runtime_checkable
class CompletionClient(Protocol):
    """One model call per ``complete``.

    ``complete_text`` is the prompt-in / string-out convenience used by
    feature code that does not need the structured response envelope.
    Failures must raise
    :class:`jobfitengine_llm_gateway.CompletionError`.
    """

    def complete(self, request: CompletionRequest) -> CompletionResponse: ...

    def complete_text(
        self, *, model: str, prompt: str, timeout_seconds: float | None = None
    ) -> str: ...


__all__ = ["CompletionClient"]
```

- [ ] **Step 4: Write `clients/fake.py`**

```python
"""Deterministic in-process fake for tests.

Returns canned text by substring match against the prompt (first match in
insertion order wins), else ``default_response``. No network. ``calls``
records ``(model, prompt_length)`` only — never the prompt text — so tests
can assert call counts without handling sensitive content.
"""

from __future__ import annotations

from ..contracts import CompletionRequest, CompletionResponse
from ..errors import CompletionError


class DeterministicFakeCompletionClient:
    """Substring-routed canned responses for deterministic tests."""

    def __init__(
        self, *, default_response: str = "", responses: dict[str, str] | None = None
    ) -> None:
        self._default = default_response
        self._responses = dict(responses or {})
        self.calls: list[tuple[str, int]] = []

    def complete(self, request: CompletionRequest) -> CompletionResponse:
        text = self.complete_text(model=request.model, prompt=request.prompt)
        return CompletionResponse(model=request.model, text=text, finish_reason="stop")

    def complete_text(
        self, *, model: str, prompt: str, timeout_seconds: float | None = None
    ) -> str:
        if not prompt:
            raise CompletionError("empty prompt")
        self.calls.append((model, len(prompt)))
        for needle, reply in self._responses.items():
            if needle in prompt:
                return reply
        return self._default


__all__ = ["DeterministicFakeCompletionClient"]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `$DC exec -w /packages/llm_gateway api python -m pytest tests/test_fake_client.py -v`
Expected: PASS (5 passed)

- [ ] **Step 6: Commit**

```bash
git add packages/llm_gateway
git commit -m "M11(llm-gateway): CompletionClient protocol + deterministic fake"
```

---

### Task 4: `LiteLLMCompletionClient`

**Files:**
- Create: `packages/llm_gateway/src/jobfitengine_llm_gateway/clients/litellm.py`
- Test: `packages/llm_gateway/tests/test_litellm_client.py`

- [ ] **Step 1: Write the failing test** (uses `httpx.MockTransport`, no network)

`packages/llm_gateway/tests/test_litellm_client.py`:

```python
import httpx
import pytest

from jobfitengine_llm_gateway.clients.litellm import LiteLLMCompletionClient
from jobfitengine_llm_gateway.errors import CompletionError


def _client(handler) -> LiteLLMCompletionClient:
    return LiteLLMCompletionClient(
        base_url="http://litellm:4000", transport=httpx.MockTransport(handler)
    )


def test_happy_path_returns_text():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/chat/completions"
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "Yes unrestricted"}, "finish_reason": "stop"}]
        })

    with _client(handler) as client:
        assert client.complete_text(model="ollama/llama3.1", prompt="p") == "Yes unrestricted"


def test_non_200_raises_with_provider_status():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="overloaded")

    with _client(handler) as client:
        with pytest.raises(CompletionError) as exc:
            client.complete_text(model="m", prompt="p")
    assert exc.value.provider_status == 503


def test_non_json_body_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    with _client(handler) as client:
        with pytest.raises(CompletionError):
            client.complete_text(model="m", prompt="p")


def test_missing_choices_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": []})

    with _client(handler) as client:
        with pytest.raises(CompletionError):
            client.complete_text(model="m", prompt="p")


def test_network_error_wrapped():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with _client(handler) as client:
        with pytest.raises(CompletionError):
            client.complete_text(model="m", prompt="p")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$DC exec -w /packages/llm_gateway api python -m pytest tests/test_litellm_client.py -v`
Expected: FAIL with `ModuleNotFoundError: ... clients.litellm`

- [ ] **Step 3: Write `clients/litellm.py`**

```python
"""HTTP client against the LiteLLM proxy in Compose (chat completions).

The OpenAI-compatible ``POST /chat/completions`` endpoint accepts a model
name and a messages array and returns ``choices[].message.content``. The
proxy fans out to Ollama / vLLM / an external provider by its own routing
config, so "local vs remote" is a proxy + model-alias concern, not a code
concern. The client owns no retry state; it enforces a per-call timeout.
Never logs prompt or response text.
"""

from __future__ import annotations

from typing import Any

import httpx

from ..contracts import CompletionRequest, CompletionResponse
from ..errors import CompletionError


class LiteLLMCompletionClient:
    """OpenAI-compatible chat-completions client."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        timeout_seconds: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=timeout_seconds,
            transport=transport,
        )

    def __enter__(self) -> "LiteLLMCompletionClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def complete(self, request: CompletionRequest) -> CompletionResponse:
        text, finish = self._chat(
            model=request.model,
            prompt=request.prompt,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            timeout_seconds=None,
        )
        return CompletionResponse(model=request.model, text=text, finish_reason=finish)

    def complete_text(
        self, *, model: str, prompt: str, timeout_seconds: float | None = None
    ) -> str:
        text, _ = self._chat(
            model=model,
            prompt=prompt,
            temperature=None,
            max_tokens=None,
            timeout_seconds=timeout_seconds,
        )
        return text

    def _chat(
        self,
        *,
        model: str,
        prompt: str,
        temperature: float | None,
        max_tokens: int | None,
        timeout_seconds: float | None,
    ) -> tuple[str, str | None]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        try:
            if timeout_seconds is not None:
                response = self._client.post(
                    "/chat/completions", json=payload, timeout=timeout_seconds
                )
            else:
                response = self._client.post("/chat/completions", json=payload)
        except httpx.HTTPError as exc:
            raise CompletionError(f"network error calling LiteLLM chat: {exc!s}") from exc

        if response.status_code != 200:
            raise CompletionError(
                f"LiteLLM chat returned HTTP {response.status_code}",
                provider_status=response.status_code,
                provider_detail=_safe_detail(response),
            )
        return _extract_text(_parse_body(response))


def _safe_detail(response: httpx.Response) -> str:
    try:
        return response.text[:500]
    except Exception:  # pragma: no cover - belt and braces
        return ""


def _parse_body(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise CompletionError(
            "LiteLLM returned non-JSON body", provider_status=response.status_code
        ) from exc


def _extract_text(body: Any) -> tuple[str, str | None]:
    if not isinstance(body, dict):
        raise CompletionError("LiteLLM response is not a JSON object")
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        raise CompletionError("LiteLLM response missing 'choices'")
    first = choices[0]
    if not isinstance(first, dict):
        raise CompletionError("LiteLLM choice is not an object")
    message = first.get("message")
    if not isinstance(message, dict) or "content" not in message:
        raise CompletionError("LiteLLM choice missing message content")
    content = message["content"]
    if not isinstance(content, str):
        raise CompletionError("LiteLLM message content is not a string")
    finish = first.get("finish_reason")
    return content, (finish if isinstance(finish, str) else None)


__all__ = ["LiteLLMCompletionClient"]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$DC exec -w /packages/llm_gateway api python -m pytest tests/test_litellm_client.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
git add packages/llm_gateway
git commit -m "M11(llm-gateway): LiteLLM chat-completions client"
```

---

### Task 5: Public exports + README

**Files:**
- Modify: `packages/llm_gateway/src/jobfitengine_llm_gateway/__init__.py`
- Create: `packages/llm_gateway/README.md`
- Test: `packages/llm_gateway/tests/test_smoke.py` (extend)

- [ ] **Step 1: Extend the smoke test**

Replace `packages/llm_gateway/tests/test_smoke.py` with:

```python
def test_public_api_exports():
    import jobfitengine_llm_gateway as g

    assert {
        "CompletionClient",
        "CompletionRequest",
        "CompletionResponse",
        "CompletionError",
        "LLMGatewayError",
        "DeterministicFakeCompletionClient",
        "LiteLLMCompletionClient",
    } <= set(g.__all__)
    # importable from the top level
    g.DeterministicFakeCompletionClient(default_response="x")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$DC exec -w /packages/llm_gateway api python -m pytest tests/test_smoke.py -v`
Expected: FAIL with `AttributeError: module ... has no attribute '__all__'` (or `CompletionClient`)

- [ ] **Step 3: Write `__init__.py`**

Replace `packages/llm_gateway/src/jobfitengine_llm_gateway/__init__.py` with:

```python
"""Internal LLM gateway abstraction for jobfitengine (completion surface).

Public surface:

* :class:`CompletionClient` Protocol — the contract every backend implements.
* :class:`LiteLLMCompletionClient` — the production HTTP client against the
  LiteLLM proxy in Compose.
* :class:`DeterministicFakeCompletionClient` — substring-routed fakes for tests.
* :class:`CompletionRequest`, :class:`CompletionResponse` — Pydantic contracts.
* :class:`CompletionError`, :class:`LLMGatewayError` — typed exceptions.

SQLAlchemy-free; depends only on ``pydantic`` and ``httpx``. The embedding
surface (M4) shares the same ``LLMGatewayError`` base and will land alongside
this module when M4 merges.
"""

from __future__ import annotations

from .clients.base import CompletionClient
from .clients.fake import DeterministicFakeCompletionClient
from .clients.litellm import LiteLLMCompletionClient
from .contracts import CompletionRequest, CompletionResponse
from .errors import CompletionError, LLMGatewayError

__all__ = [
    "CompletionClient",
    "CompletionError",
    "CompletionRequest",
    "CompletionResponse",
    "DeterministicFakeCompletionClient",
    "LLMGatewayError",
    "LiteLLMCompletionClient",
]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$DC exec -w /packages/llm_gateway api python -m pytest tests/ -v`
Expected: PASS (all gateway tests green)

- [ ] **Step 5: Write `packages/llm_gateway/README.md`**

```markdown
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
```

- [ ] **Step 6: Commit**

```bash
git add packages/llm_gateway
git commit -m "M11(llm-gateway): public exports + README"
```

---

## Phase 2 — Prompts package (`packages/ai`, `jobfitengine_ai`)

### Task 6: Bootstrap the AI package

**Files:**
- Create: `packages/ai/pyproject.toml`
- Create: `packages/ai/src/jobfitengine_ai/__init__.py`
- Create: `packages/ai/src/jobfitengine_ai/prompts/__init__.py`
- Create: `packages/ai/src/jobfitengine_ai/prompts/library/.gitkeep`
- Create: `packages/ai/tests/__init__.py`
- Create: `packages/ai/tests/test_smoke.py`
- Modify: `apps/api/Dockerfile`, `Makefile`

- [ ] **Step 1: Create `packages/ai/pyproject.toml`**

```toml
[project]
name = "jobfitengine-ai"
version = "0.1.0"
description = "Application-AI layer: versioned prompts (and, later, RAG, agents, evaluators)"
requires-python = ">=3.12"
dependencies = [
  "pydantic>=2.8.0",
  "PyYAML>=6.0.0",
]

[project.optional-dependencies]
dev = [
  "pytest>=8.3.0",
  "ruff>=0.6.0",
  "mypy>=1.11.0",
  "pylint>=3.2.0",
  "vulture>=2.11",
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
include = ["jobfitengine_ai*"]

[tool.setuptools.package-data]
jobfitengine_ai = ["prompts/library/**/*.yaml"]
```

- [ ] **Step 2: Create the `__init__` files and the library dir placeholder**

`packages/ai/src/jobfitengine_ai/__init__.py`:

```python
"""Application-AI layer for jobfitengine: versioned prompts and AI utilities."""

from __future__ import annotations
```

`packages/ai/src/jobfitengine_ai/prompts/__init__.py`:

```python
from __future__ import annotations
```

`packages/ai/tests/__init__.py`:

```python
```

`packages/ai/src/jobfitengine_ai/prompts/library/.gitkeep`: (empty file)

- [ ] **Step 3: Write the smoke test**

`packages/ai/tests/test_smoke.py`:

```python
def test_package_imports():
    import jobfitengine_ai  # noqa: F401
    import jobfitengine_ai.prompts  # noqa: F401
```

- [ ] **Step 4: Install editable + run smoke test**

Run: `$DC exec api pip install -e /packages/ai`
Then: `$DC exec -w /packages/ai api python -m pytest tests/test_smoke.py -v`
Expected: PASS

- [ ] **Step 5: Wire Dockerfile + Makefile**

In `apps/api/Dockerfile`, add `&& pip install -e /packages/ai \` immediately after the `llm_gateway` line added in Task 1 (both must precede `normalization`).

In `Makefile`: add `test-ai lint-ai` to `.PHONY`; add `test-ai` to the `test-packages` list and `lint-ai` to `lint-packages`; add targets:

```makefile
test-ai:
	$(_dev_cmd) exec -w /packages/ai api python -m pytest

lint-ai:
	$(_dev_cmd) exec -w /packages/ai api ruff check .
	$(_dev_cmd) exec -w /packages/ai api python -m pylint src/jobfitengine_ai tests
```

- [ ] **Step 6: Commit**

```bash
git add packages/ai apps/api/Dockerfile Makefile
git commit -m "M11(ai): bootstrap jobfitengine_ai prompts package"
```

---

### Task 7: `PromptTemplate` model

**Files:**
- Create: `packages/ai/src/jobfitengine_ai/prompts/model.py`
- Test: `packages/ai/tests/test_prompt_model.py`

- [ ] **Step 1: Write the failing test**

`packages/ai/tests/test_prompt_model.py`:

```python
import pytest
from pydantic import ValidationError

from jobfitengine_ai.prompts.model import PromptError, PromptTemplate


def _valid() -> PromptTemplate:
    return PromptTemplate(
        key="t/x",
        version=1,
        description="d",
        input_vars=("extracted.description_plain",),
        template="Answer using {extracted.description_plain}",
    )


def test_render_substitutes_declared_vars():
    tmpl = _valid()
    assert tmpl.render({"extracted.description_plain": "REMOTE OK"}) == "Answer using REMOTE OK"


def test_undeclared_placeholder_rejected():
    with pytest.raises(ValidationError):
        PromptTemplate(
            key="t/x", version=1, description="d",
            input_vars=(),
            template="uses {extracted.foo}",
        )


def test_declared_but_unused_var_rejected():
    with pytest.raises(ValidationError):
        PromptTemplate(
            key="t/x", version=1, description="d",
            input_vars=("extracted.foo",),
            template="no placeholders here",
        )


def test_version_must_be_positive():
    with pytest.raises(ValidationError):
        PromptTemplate(
            key="t/x", version=0, description="d",
            input_vars=(), template="static",
        )


def test_render_missing_value_raises_prompt_error():
    tmpl = _valid()
    with pytest.raises(PromptError):
        tmpl.render({})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$DC exec -w /packages/ai api python -m pytest tests/test_prompt_model.py -v`
Expected: FAIL with `ModuleNotFoundError: ... prompts.model`

- [ ] **Step 3: Write `prompts/model.py`**

```python
"""Versioned prompt template contract.

A prompt is a contract-bearing artifact: it declares its input variables,
optionally its allowed outputs and refusal output, and a template whose
``{placeholder}`` tokens must match the declared inputs exactly. The model
knows nothing about how values are resolved — ``render`` takes a plain dict.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][\w.]*)\}")


class PromptError(Exception):
    """Raised when a prompt is invalid or cannot be rendered."""


class PromptTemplate(BaseModel):
    """One versioned prompt. Validated on construction."""

    model_config = ConfigDict(frozen=True)

    key: str
    version: int
    description: str
    input_vars: tuple[str, ...]
    allowed_outputs: tuple[str, ...] | None = None
    refusal_output: str | None = None
    template: str

    @field_validator("version")
    @classmethod
    def _version_positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("version must be >= 1")
        return v

    @model_validator(mode="after")
    def _placeholders_match_input_vars(self) -> "PromptTemplate":
        found = set(_PLACEHOLDER_RE.findall(self.template))
        declared = set(self.input_vars)
        if found != declared:
            raise ValueError(
                f"prompt {self.key!r}: template placeholders {sorted(found)} must equal "
                f"input_vars {sorted(declared)} "
                f"(undeclared in template: {sorted(found - declared)}; "
                f"declared but unused: {sorted(declared - found)})"
            )
        return self

    def render(self, values: dict[str, str]) -> str:
        def _sub(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in values:
                raise PromptError(f"prompt {self.key!r}: missing value for {name!r}")
            return values[name]

        return _PLACEHOLDER_RE.sub(_sub, self.template)


__all__ = ["PromptError", "PromptTemplate"]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$DC exec -w /packages/ai api python -m pytest tests/test_prompt_model.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
git add packages/ai
git commit -m "M11(ai): PromptTemplate model with placeholder validation"
```

---

### Task 8: Prompt registry + first prompt

**Files:**
- Create: `packages/ai/src/jobfitengine_ai/prompts/registry.py`
- Create: `packages/ai/src/jobfitengine_ai/prompts/library/normalization/work_from_anywhere.yaml`
- Test: `packages/ai/tests/test_prompt_registry.py`

- [ ] **Step 1: Write the failing test**

`packages/ai/tests/test_prompt_registry.py`:

```python
import pytest

from jobfitengine_ai.prompts.model import PromptError
from jobfitengine_ai.prompts.registry import get_prompt


def test_loads_work_from_anywhere_prompt():
    tmpl = get_prompt("normalization/work_from_anywhere")
    assert tmpl.key == "normalization/work_from_anywhere"
    assert tmpl.version >= 1
    assert tmpl.input_vars == ("extracted.description_plain",)
    assert "Can not tell" in (tmpl.allowed_outputs or ())


def test_render_with_description():
    tmpl = get_prompt("normalization/work_from_anywhere")
    rendered = tmpl.render({"extracted.description_plain": "Fully remote, work anywhere."})
    assert "Fully remote, work anywhere." in rendered


def test_unknown_key_raises():
    with pytest.raises(PromptError):
        get_prompt("normalization/does_not_exist")


def test_cache_returns_same_object():
    assert get_prompt("normalization/work_from_anywhere") is get_prompt(
        "normalization/work_from_anywhere"
    )
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$DC exec -w /packages/ai api python -m pytest tests/test_prompt_registry.py -v`
Expected: FAIL with `ModuleNotFoundError: ... prompts.registry`

- [ ] **Step 3: Write the prompt file**

`packages/ai/src/jobfitengine_ai/prompts/library/normalization/work_from_anywhere.yaml`:

```yaml
key: normalization/work_from_anywhere
version: 1
description: Classify whether a job allows work-from-anywhere.
input_vars:
  - extracted.description_plain
allowed_outputs:
  - "Can not tell"
  - "Not it does not"
  - "Yes unrestricted"
  - "Yes with restrictions"
refusal_output: "Can not tell"
template: |
  Based on the following job description, say whether the job allows work from
  anywhere. Answer with exactly one of: 'Can not tell', 'Not it does not',
  'Yes unrestricted', 'Yes with restrictions'.

  Job description:
  {extracted.description_plain}
```

- [ ] **Step 4: Write `prompts/registry.py`**

```python
"""Load + cache versioned prompt templates from the package library."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from .model import PromptError, PromptTemplate

_LIBRARY = Path(__file__).parent / "library"


@lru_cache(maxsize=None)
def get_prompt(key: str) -> PromptTemplate:
    """Return the validated :class:`PromptTemplate` for ``key`` (e.g. ``a/b``)."""
    path = _LIBRARY / f"{key}.yaml"
    if not path.is_file():
        raise PromptError(f"unknown prompt key {key!r} (looked for {path})")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise PromptError(f"prompt {key!r}: invalid YAML: {exc!s}") from exc
    if not isinstance(data, dict):
        raise PromptError(f"prompt {key!r}: top-level YAML must be a mapping")
    try:
        tmpl = PromptTemplate.model_validate(data)
    except ValueError as exc:
        raise PromptError(f"prompt {key!r}: invalid template: {exc!s}") from exc
    if tmpl.key != key:
        raise PromptError(f"prompt file declares key {tmpl.key!r}, requested {key!r}")
    return tmpl


__all__ = ["get_prompt"]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `$DC exec -w /packages/ai api python -m pytest tests/test_prompt_registry.py -v`
Expected: PASS (4 passed)

- [ ] **Step 6: Commit**

```bash
git add packages/ai
git commit -m "M11(ai): prompt registry + work_from_anywhere prompt"
```

---

### Task 9: Public exports + README

**Files:**
- Modify: `packages/ai/src/jobfitengine_ai/prompts/__init__.py`
- Create: `packages/ai/README.md`
- Test: `packages/ai/tests/test_smoke.py` (extend)

- [ ] **Step 1: Extend the smoke test**

Replace `packages/ai/tests/test_smoke.py` with:

```python
def test_public_prompts_api():
    from jobfitengine_ai.prompts import PromptError, PromptTemplate, get_prompt

    assert PromptError is not None
    assert PromptTemplate is not None
    assert get_prompt("normalization/work_from_anywhere").version >= 1
```

- [ ] **Step 2: Run to verify it fails**

Run: `$DC exec -w /packages/ai api python -m pytest tests/test_smoke.py -v`
Expected: FAIL with `ImportError: cannot import name 'get_prompt' from 'jobfitengine_ai.prompts'`

- [ ] **Step 3: Write `prompts/__init__.py`**

```python
"""Versioned prompt artifacts for jobfitengine.

Prompts are contract-bearing: each declares its input variables, optional
allowed outputs, and a refusal output. They live as YAML under ``library/``
and are loaded + validated by :func:`get_prompt`.
"""

from __future__ import annotations

from .model import PromptError, PromptTemplate
from .registry import get_prompt

__all__ = ["PromptError", "PromptTemplate", "get_prompt"]
```

- [ ] **Step 4: Run to verify it passes**

Run: `$DC exec -w /packages/ai api python -m pytest tests/ -v`
Expected: PASS (all ai tests green)

- [ ] **Step 5: Write `packages/ai/README.md`**

```markdown
# jobfitengine_ai

The application-AI layer. Today it owns **versioned prompts**; RAG, agents, and
evaluators are planned siblings. Depends on `pydantic` + `PyYAML`. It does **not**
import domain packages — `PromptTemplate.render` takes a plain dict.

## Prompts

Prompts are versioned YAML under `src/jobfitengine_ai/prompts/library/<key>.yaml`
and loaded via `get_prompt(key)`. Per AGENTS.md, every prompt declares an input
contract, an output schema, and a refusal condition:

```yaml
key: normalization/work_from_anywhere
version: 1
description: Classify whether a job allows work-from-anywhere.
input_vars: ["extracted.description_plain"]
allowed_outputs: ["Can not tell", "Not it does not", "Yes unrestricted", "Yes with restrictions"]
refusal_output: "Can not tell"
template: |
  ... {extracted.description_plain}
```

**Validation:** the `{placeholder}` tokens in `template` must exactly equal
`input_vars` (checked on load). `render(values)` substitutes them; a missing
value raises `PromptError`.

**Adding a prompt:** create the YAML file, choose a stable `key` matching its path,
start at `version: 1`, and bump `version` on meaningful wording changes (git is the
history). Reference it from portal config via `prompt_key`.
```

- [ ] **Step 6: Commit**

```bash
git add packages/ai
git commit -m "M11(ai): public prompts API + README"
```

---

## Phase 3 — Wire all `job_versions` fields (`packages/normalization`)

### Task 10: Coercion registry

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/normalizers/coerce.py`
- Test: `packages/normalization/tests/test_coerce.py`

- [ ] **Step 1: Write the failing test**

`packages/normalization/tests/test_coerce.py`:

```python
from decimal import Decimal

from jobfitengine_normalization.enums import EducationLevel, Seniority, WfaPolicy
from jobfitengine_normalization.normalizers.coerce import (
    CANONICAL_FIELD_COERCERS,
    make_enum_coercer,
    to_bool,
    to_clean_str,
    to_decimal_in_range,
    to_int_in_range,
    to_str_list,
)


def test_enum_coercer_known_and_unknown():
    coerce = make_enum_coercer(WfaPolicy)
    assert coerce("unlimited") is WfaPolicy.UNLIMITED
    assert coerce("nope") is None
    assert coerce(WfaPolicy.NONE) is WfaPolicy.NONE
    assert coerce(None) is None


def test_int_in_range():
    coerce = to_int_in_range(0, 366)
    assert coerce("30") == 30
    assert coerce(400) is None
    assert coerce(-1) is None
    assert coerce("x") is None
    assert coerce(True) is None  # bools are not ints here


def test_decimal_in_range():
    coerce = to_decimal_in_range(0, 80)
    assert coerce("5.5") == Decimal("5.5")
    assert coerce("100") is None
    assert coerce("abc") is None


def test_to_bool():
    assert to_bool("yes") is True
    assert to_bool("False") is False
    assert to_bool(True) is True
    assert to_bool("maybe") is None


def test_to_str_list():
    assert to_str_list(["a", " b ", "", 3]) == ["a", "b"]
    assert to_str_list("a,b") is None
    assert to_str_list([]) is None


def test_to_clean_str():
    assert to_clean_str("  hi  ") == "hi"
    assert to_clean_str(None) is None


def test_registry_covers_expected_fields():
    assert set(CANONICAL_FIELD_COERCERS) == {
        "language_of_listing", "seniority", "work_from_anywhere", "wfa_days_per_year",
        "timezone_overlap_hours", "relocation_offered", "visa_sponsorship",
        "experience_min_years", "experience_max_years", "education_min", "skills",
    }
    assert CANONICAL_FIELD_COERCERS["education_min"]("bachelor") is EducationLevel.BACHELOR
    assert CANONICAL_FIELD_COERCERS["seniority"]("senior") is Seniority.SENIOR
```

- [ ] **Step 2: Run to verify it fails**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_coerce.py -v`
Expected: FAIL with `ModuleNotFoundError: ... normalizers.coerce`

- [ ] **Step 3: Write `normalizers/coerce.py`**

```python
"""Pure coercers mapping extracted raw values to typed canonical values.

Every coercer returns the typed value or ``None`` and never raises, so
constructing the validated ``NormalizedJobVersion`` cannot fail on a bad
extracted value. Out-of-range / unknown-enum / unparseable inputs all collapse
to ``None`` (NULL over an ``unspecified`` sentinel).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any, Callable, TypeVar

from ..enums import EducationLevel, Seniority, VisaSponsorship, WfaPolicy
from ..transformers.string_cleanup import clean_string

Coercer = Callable[[Any], Any]
_E = TypeVar("_E", bound=StrEnum)

_TRUE = {"true", "yes", "y", "1", "t"}
_FALSE = {"false", "no", "n", "0", "f"}


def to_clean_str(value: Any) -> str | None:
    if value is None:
        return None
    return clean_string(value if isinstance(value, str) else str(value))


def make_enum_coercer(enum_cls: type[_E]) -> Coercer:
    members = {e.value for e in enum_cls}

    def _coerce(value: Any) -> _E | None:
        if isinstance(value, enum_cls):
            return value
        if isinstance(value, str) and value in members:
            return enum_cls(value)
        return None

    return _coerce


def to_int_in_range(lo: int, hi: int) -> Coercer:
    def _coerce(value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        try:
            n = int(value)
        except (TypeError, ValueError):
            return None
        return n if lo <= n <= hi else None

    return _coerce


def to_decimal_in_range(lo: int, hi: int) -> Coercer:
    def _coerce(value: Any) -> Decimal | None:
        if isinstance(value, bool):
            return None
        try:
            d = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            return None
        return d if Decimal(lo) <= d <= Decimal(hi) else None

    return _coerce


def to_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        s = value.strip().lower()
        if s in _TRUE:
            return True
        if s in _FALSE:
            return False
    return None


def to_str_list(value: Any) -> list[str] | None:
    if not isinstance(value, (list, tuple)):
        return None
    cleaned = [clean_string(v) for v in value if isinstance(v, str)]
    out = [v for v in cleaned if v]
    return out or None


CANONICAL_FIELD_COERCERS: dict[str, Coercer] = {
    "language_of_listing": to_clean_str,
    "seniority": make_enum_coercer(Seniority),
    "work_from_anywhere": make_enum_coercer(WfaPolicy),
    "wfa_days_per_year": to_int_in_range(0, 366),
    "timezone_overlap_hours": to_int_in_range(0, 24),
    "relocation_offered": to_bool,
    "visa_sponsorship": make_enum_coercer(VisaSponsorship),
    "experience_min_years": to_decimal_in_range(0, 80),
    "experience_max_years": to_decimal_in_range(0, 80),
    "education_min": make_enum_coercer(EducationLevel),
    "skills": to_str_list,
}

__all__ = [
    "CANONICAL_FIELD_COERCERS",
    "Coercer",
    "make_enum_coercer",
    "to_bool",
    "to_clean_str",
    "to_decimal_in_range",
    "to_int_in_range",
    "to_str_list",
]
```

- [ ] **Step 4: Run to verify it passes**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_coerce.py -v`
Expected: PASS (7 passed)

- [ ] **Step 5: Commit**

```bash
git add packages/normalization
git commit -m "M11(normalization): coercion registry for canonical fields"
```

---

### Task 11: Wire the registry into the pipeline

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/pipeline.py`
- Test: `packages/normalization/tests/test_pipeline_field_wiring.py`

- [ ] **Step 1: Write the failing test**

`packages/normalization/tests/test_pipeline_field_wiring.py`:

```python
from decimal import Decimal

from jobfitengine_normalization.config import FieldMappingConfig
from jobfitengine_normalization.enums import Seniority, WfaPolicy
from jobfitengine_normalization.pipeline import NormalizationPipeline


def _envelope(raw: dict) -> dict:
    return {
        "portal_id": "p", "external_id": "e", "canonical_url": "http://x/1",
        "content_hash": "sha256:abc", "raw": raw,
    }


def _run(raw: dict, fields: dict) -> object:
    cfg = FieldMappingConfig.model_validate({"fields": fields})
    return NormalizationPipeline(normalizer_version="t").run(envelope=_envelope(raw), config=cfg)


def test_enum_and_numeric_fields_flow_to_contract():
    nv = _run(
        {"title": "Eng", "wfa": "unlimited", "sen": "senior", "days": "30"},
        {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "work_from_anywhere": [{"strategy": "jsonpath", "path": "raw.wfa"}],
            "seniority": [{"strategy": "jsonpath", "path": "raw.sen"}],
            "wfa_days_per_year": [{"strategy": "jsonpath", "path": "raw.days"}],
        },
    )
    assert nv.work_from_anywhere is WfaPolicy.UNLIMITED
    assert nv.seniority is Seniority.SENIOR
    assert nv.wfa_days_per_year == 30


def test_bad_enum_value_becomes_none():
    nv = _run(
        {"title": "Eng", "wfa": "definitely"},
        {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "work_from_anywhere": [{"strategy": "jsonpath", "path": "raw.wfa"}],
        },
    )
    assert nv.work_from_anywhere is None


def test_out_of_range_numeric_becomes_none_not_crash():
    nv = _run(
        {"title": "Eng", "exp": "999"},
        {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "experience_min_years": [{"strategy": "jsonpath", "path": "raw.exp"}],
        },
    )
    assert nv.experience_min_years is None


def test_decimal_in_range_flows():
    nv = _run(
        {"title": "Eng", "exp": "5"},
        {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "experience_min_years": [{"strategy": "jsonpath", "path": "raw.exp"}],
        },
    )
    assert nv.experience_min_years == Decimal("5")
```

- [ ] **Step 2: Run to verify it fails**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_pipeline_field_wiring.py -v`
Expected: FAIL — `work_from_anywhere`/`seniority` etc. are `None` (pipeline doesn't emit them yet).

- [ ] **Step 3: Add the import** at the top of `pipeline.py`, alongside the other extractor imports (after the `from .extractors... ` block, near line 36):

```python
from .normalizers.coerce import CANONICAL_FIELD_COERCERS
```

- [ ] **Step 4: Emit the registry fields in `_assemble`**

`_assemble` currently ends with a single `return { ... }` dict literal (lines ~321-349). Change the opening `return {` to assign to a variable, then append the registry loop before returning. Specifically, change:

```python
        return {
            "title": clean_string(extracted.get("title")),
```
to:
```python
        assembled: dict[str, Any] = {
            "title": clean_string(extracted.get("title")),
```

and change the closing of that dict literal:

```python
            "locations": normalize_locations(raw_locations, country_hint=country_hint),
            "languages": languages,
        }
```
to:
```python
            "locations": normalize_locations(raw_locations, country_hint=country_hint),
            "languages": languages,
        }
        for field, coerce in CANONICAL_FIELD_COERCERS.items():
            assembled[field] = coerce(extracted.get(field))
        return assembled
```

- [ ] **Step 5: Pass the new fields into the contract in `run()`**

In `run()`, the `NormalizedJobVersion(...)` call has the line
`remote_policy=assembled["remote_policy"],` (around line 161). Immediately
after it, insert:

```python
            language_of_listing=assembled["language_of_listing"],
            seniority=assembled["seniority"],
            work_from_anywhere=assembled["work_from_anywhere"],
            wfa_days_per_year=assembled["wfa_days_per_year"],
            timezone_overlap_hours=assembled["timezone_overlap_hours"],
            relocation_offered=assembled["relocation_offered"],
            visa_sponsorship=assembled["visa_sponsorship"],
            experience_min_years=assembled["experience_min_years"],
            experience_max_years=assembled["experience_max_years"],
            education_min=assembled["education_min"],
            skills=assembled["skills"],
```

- [ ] **Step 6: Run the new test + the existing pipeline suite (no regressions)**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_pipeline_field_wiring.py tests/test_pipeline_smoke.py tests/test_pipeline_per_portal_golden.py -v`
Expected: PASS (new tests green; existing golden/smoke unchanged — the new fields default to `None` for portals that don't configure them, which the contract already allowed).

- [ ] **Step 7: Commit**

```bash
git add packages/normalization
git commit -m "M11(normalization): wire all job_versions fields via coercion registry"
```

---

### Task 12: Flag coercion failures as INVALID

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/pipeline.py` (`_validate`)
- Test: `packages/normalization/tests/test_pipeline_field_wiring.py` (extend)

- [ ] **Step 1: Add the failing test** (append to `test_pipeline_field_wiring.py`)

```python
from jobfitengine_normalization.enums import ValidationStatus


def test_coercion_failure_is_flagged_invalid():
    cfg = FieldMappingConfig.model_validate({"fields": {
        "title": [{"strategy": "jsonpath", "path": "raw.title"}],
        "work_from_anywhere": [{"strategy": "jsonpath", "path": "raw.wfa"}],
    }})
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"title": "Eng", "wfa": "definitely"}), config=cfg
    )
    meta = nv.extraction_metadata["work_from_anywhere"]
    assert meta["validation_status"] == ValidationStatus.INVALID.value
    assert any(e.field == "work_from_anywhere" for e in nv.extraction_errors)
```

- [ ] **Step 2: Run to verify it fails**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_pipeline_field_wiring.py::test_coercion_failure_is_flagged_invalid -v`
Expected: FAIL — status is still `valid` (no INVALID branch yet).

- [ ] **Step 3: Extend `_validate`**

In `pipeline.py`, add the import next to the coerce import:

```python
from .normalizers.coerce import CANONICAL_FIELD_COERCERS
```
(already added in Task 11 — no change needed if present).

In `_validate`, the per-field loop has an `elif field in _CURRENCY_FIELDS:` branch (around line 389). Add a new branch after it:

```python
            elif field in CANONICAL_FIELD_COERCERS:
                if normalized is None and not _is_blank(extracted.get(field)):
                    invalid_reason = "value could not be coerced to the canonical type"
```

- [ ] **Step 4: Run to verify it passes**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_pipeline_field_wiring.py -v`
Expected: PASS (all field-wiring tests green)

- [ ] **Step 5: Commit**

```bash
git add packages/normalization
git commit -m "M11(normalization): flag coercion failures as INVALID in metadata"
```

---

## Phase 4 — Real `llm` extractor + integration

### Task 13: Declare deps + switch config to `prompt_key`

**Files:**
- Modify: `packages/normalization/pyproject.toml`
- Modify: `apps/api/Dockerfile` (reorder already done in Tasks 1 & 6 — verify)
- Modify: `packages/normalization/src/jobfitengine_normalization/config.py`
- Test: `packages/normalization/tests/test_config_prompt_key.py`

- [ ] **Step 1: Add the new deps to `packages/normalization/pyproject.toml`**

In the `dependencies` list, after `"jobfitengine-ingestion",` add:

```toml
  "jobfitengine-ai",
  "jobfitengine-llm-gateway",
```

- [ ] **Step 2: Reinstall normalization editable (picks up new metadata)**

Run: `$DC exec api pip install -e /packages/normalization`
Expected: succeeds (jobfitengine-ai and jobfitengine-llm-gateway already installed in Tasks 1 & 6).

- [ ] **Step 3: Write the failing test**

`packages/normalization/tests/test_config_prompt_key.py`:

```python
import pytest
from pydantic import ValidationError

from jobfitengine_normalization.config import FieldStrategy


def test_prompt_key_is_accepted():
    s = FieldStrategy(strategy="llm", prompt_key="normalization/work_from_anywhere")
    assert s.prompt_key == "normalization/work_from_anywhere"


def test_inline_prompt_is_rejected():
    with pytest.raises(ValidationError):
        FieldStrategy(strategy="llm", prompt="inline text no longer allowed")
```

- [ ] **Step 4: Run to verify it fails**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_config_prompt_key.py -v`
Expected: FAIL — `prompt_key` unknown / `prompt` still accepted.

- [ ] **Step 5: Edit `config.py`**

In `FieldStrategy` (around lines 29-34), replace:

```python
    strategy: str
    path: str | None = None
    pattern: str | None = None
    value: Any = None
    prompt: str | None = None
    timeout_seconds: float | None = None
```
with:
```python
    strategy: str
    path: str | None = None
    pattern: str | None = None
    value: Any = None
    prompt_key: str | None = None
    timeout_seconds: float | None = None
```

- [ ] **Step 6: Run to verify it passes**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_config_prompt_key.py -v`
Expected: PASS (2 passed)

- [ ] **Step 7: Commit**

```bash
git add packages/normalization
git commit -m "M11(normalization): depend on ai+gateway; FieldStrategy.prompt -> prompt_key"
```

---

### Task 14: Implement the `llm` extractor

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/llm.py`
- Test: `packages/normalization/tests/test_extractor_llm.py`

- [ ] **Step 1: Write the failing test**

`packages/normalization/tests/test_extractor_llm.py`:

```python
import logging

from jobfitengine_llm_gateway import DeterministicFakeCompletionClient
from jobfitengine_llm_gateway.errors import CompletionError

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors.base import ExtractorContext
from jobfitengine_normalization.extractors.llm import LLMExtractor


def _ctx(description: str | None) -> ExtractorContext:
    extracted = {} if description is None else {"description_plain": description}
    return ExtractorContext(raw={}, envelope={"raw": {}}, extracted=extracted)


def _spec() -> FieldStrategy:
    return FieldStrategy(strategy="llm", prompt_key="normalization/work_from_anywhere")


def test_happy_path_returns_model_text():
    client = DeterministicFakeCompletionClient(
        default_response="Can not tell",
        responses={"work from anywhere": "Yes unrestricted"},
    )
    ext = LLMExtractor(client, "test-model")
    res = ext.extract(_spec(), _ctx("Fully remote role."))
    assert res.found is True
    assert res.raw_value == "Yes unrestricted"
    assert res.source_path.startswith("llm:normalization/work_from_anywhere@v")


def test_no_client_falls_through():
    res = LLMExtractor(None, None).extract(_spec(), _ctx("x"))
    assert res.found is False


def test_missing_prompt_key_falls_through():
    client = DeterministicFakeCompletionClient(default_response="x")
    res = LLMExtractor(client, "m").extract(FieldStrategy(strategy="llm"), _ctx("x"))
    assert res.found is False
    assert "prompt_key" in (res.error or "")


def test_blank_input_var_falls_through():
    client = DeterministicFakeCompletionClient(default_response="x")
    res = LLMExtractor(client, "m").extract(_spec(), _ctx(None))
    assert res.found is False


def test_gateway_error_falls_through(monkeypatch):
    class Boom:
        def complete_text(self, **_):
            raise CompletionError("upstream down")

    res = LLMExtractor(Boom(), "m").extract(_spec(), _ctx("desc"))
    assert res.found is False
    assert "upstream down" in (res.error or "")


def test_blank_response_falls_through():
    client = DeterministicFakeCompletionClient(default_response="   ")
    res = LLMExtractor(client, "m").extract(_spec(), _ctx("desc"))
    assert res.found is False


def test_prompt_text_is_never_logged(caplog):
    client = DeterministicFakeCompletionClient(default_response="Yes unrestricted")
    with caplog.at_level(logging.DEBUG):
        LLMExtractor(client, "m").extract(_spec(), _ctx("SENSITIVE DESCRIPTION TEXT"))
    assert "SENSITIVE DESCRIPTION TEXT" not in caplog.text
    assert "Yes unrestricted" not in caplog.text
```

- [ ] **Step 2: Run to verify it fails**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_extractor_llm.py -v`
Expected: FAIL — current `LLMExtractor` is the stub (takes no args; always `found=False`).

- [ ] **Step 3: Rewrite `extractors/llm.py`**

```python
"""LLM extractor: render a versioned prompt and call the completion gateway.

Returns ``found=False`` (fall through to the next strategy, never raises) when
the gateway is not configured, the prompt is missing/unknown, a declared input
variable is blank, the gateway errors, or the response is blank. Never logs the
prompt or the response text (they may contain sensitive content).
"""

from __future__ import annotations

from time import perf_counter
from typing import TYPE_CHECKING, Any

from jobfitengine_ai.prompts import PromptError, get_prompt
from jobfitengine_llm_gateway import LLMGatewayError
from jobfitengine_shared.logging import get_logger

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext, _resolve_path

if TYPE_CHECKING:
    from jobfitengine_llm_gateway import CompletionClient

log = get_logger("normalization", "general")


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


class LLMExtractor:
    name = "llm"

    def __init__(
        self, completion_client: "CompletionClient | None" = None, model: str | None = None
    ) -> None:
        self._client = completion_client
        self._model = model

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if self._client is None or self._model is None:
            return ExtractionResult(
                found=False, strategy=self.name, error="llm gateway not configured"
            )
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

        prompt = tmpl.render(values)
        started = perf_counter()
        try:
            text = self._client.complete_text(
                model=self._model, prompt=prompt, timeout_seconds=spec.timeout_seconds
            )
        except LLMGatewayError as err:
            log.warn(
                "llm extraction failed", prompt_key=spec.prompt_key,
                model=self._model, error_type=type(err).__name__,
            )
            return ExtractionResult(found=False, strategy=self.name, error=str(err))
        elapsed_ms = round((perf_counter() - started) * 1000)

        text = (text or "").strip()
        if not text:
            log.debug(
                "llm extraction empty", prompt_key=spec.prompt_key,
                model=self._model, latency_ms=elapsed_ms,
            )
            return ExtractionResult(
                found=False, strategy=self.name, source_path=f"llm:{spec.prompt_key}"
            )
        log.debug(
            "llm extraction ok", prompt_key=spec.prompt_key,
            model=self._model, latency_ms=elapsed_ms,
        )
        return ExtractionResult(
            found=True, raw_value=text, strategy=self.name,
            source_path=f"llm:{spec.prompt_key}@v{tmpl.version}",
        )
```

Note: `test_gateway_error_falls_through` raises `CompletionError`, a subclass of
`LLMGatewayError`, so it is caught. A non-gateway bug would (correctly) propagate.

- [ ] **Step 4: Run to verify it passes**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_extractor_llm.py -v`
Expected: PASS (7 passed)

- [ ] **Step 5: Commit**

```bash
git add packages/normalization
git commit -m "M11(normalization): implement real llm extractor with prompt templating"
```

---

### Task 15: Inject the client into the pipeline (+ e2e)

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/pipeline.py` (`__init__`)
- Test: `packages/normalization/tests/test_pipeline_llm_e2e.py`

- [ ] **Step 1: Write the failing test**

`packages/normalization/tests/test_pipeline_llm_e2e.py`:

```python
from jobfitengine_llm_gateway import DeterministicFakeCompletionClient

from jobfitengine_normalization.config import FieldMappingConfig
from jobfitengine_normalization.enums import WfaPolicy
from jobfitengine_normalization.pipeline import NormalizationPipeline


def _cfg() -> FieldMappingConfig:
    return FieldMappingConfig.model_validate({
        "fields": {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "description_plain": [{"strategy": "html_to_text", "path": "raw.description_html"}],
            "work_from_anywhere_raw": [
                {"strategy": "llm", "prompt_key": "normalization/work_from_anywhere"}
            ],
            "work_from_anywhere": [
                {
                    "strategy": "enum_mapping",
                    "path": "extracted.work_from_anywhere_raw",
                    "mapping": {
                        "Not it does not": "none",
                        "Yes unrestricted": "unlimited",
                        "Yes with restrictions": "capped",
                    },
                }
            ],
        }
    })


def _envelope() -> dict:
    return {
        "portal_id": "p", "external_id": "e", "canonical_url": "http://x/1",
        "content_hash": "sha256:abc",
        "raw": {"title": "Engineer", "description_html": "<p>Work from anywhere, fully remote.</p>"},
    }


def test_llm_chain_populates_work_from_anywhere():
    client = DeterministicFakeCompletionClient(
        default_response="Can not tell",
        responses={"work from anywhere": "Yes unrestricted"},
    )
    pipeline = NormalizationPipeline(
        normalizer_version="t", completion_client=client, completion_model="test-model"
    )
    nv = pipeline.run(envelope=_envelope(), config=_cfg())
    assert nv.work_from_anywhere is WfaPolicy.UNLIMITED


def test_llm_field_without_client_falls_through_no_crash():
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope(), config=_cfg()
    )
    assert nv.work_from_anywhere is None
    assert any(e.field == "work_from_anywhere_raw" for e in nv.extraction_errors)
```

- [ ] **Step 2: Run to verify it fails**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_pipeline_llm_e2e.py -v`
Expected: FAIL — `NormalizationPipeline.__init__` has no `completion_client` argument.

- [ ] **Step 3: Edit `pipeline.py` `__init__`**

Add the TYPE_CHECKING import near the top of the file:

```python
from typing import TYPE_CHECKING, Any
```
(the module already imports `Any`; add `TYPE_CHECKING`). Then below the imports:

```python
if TYPE_CHECKING:
    from jobfitengine_llm_gateway import CompletionClient
```

Change the constructor signature and the `llm` entry. Replace:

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
with:
```python
    def __init__(
        self, *,
        normalizer_version: str,
        enum_fuzzy_defaults: EnumFuzzyDefaults | None = None,
        completion_client: "CompletionClient | None" = None,
        completion_model: str | None = None,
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
            "llm": LLMExtractor(completion_client, completion_model),
        }
```

- [ ] **Step 4: Run to verify it passes**

Run: `$DC exec -w /packages/normalization api python -m pytest tests/test_pipeline_llm_e2e.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Run the full normalization suite (no regressions)**

Run: `$DC exec -w /packages/normalization api python -m pytest -q`
Expected: PASS (entire package green)

- [ ] **Step 6: Commit**

```bash
git add packages/normalization
git commit -m "M11(normalization): inject completion client into pipeline (optional)"
```

---

### Task 16: Settings fields

**Files:**
- Modify: `apps/api/app/core/config.py`
- Test: `apps/api/tests/test_settings_llm.py`

- [ ] **Step 1: Write the failing test**

`apps/api/tests/test_settings_llm.py`:

```python
from app.core.config import Settings


def test_llm_settings_defaults(monkeypatch):
    # Clear any values the container injects via .env so we assert the code defaults.
    for var in [
        "LITELLM_BASE_URL", "LITELLM_MASTER_KEY",
        "DEFAULT_CHAT_MODEL", "LLM_COMPLETION_TIMEOUT_SECONDS",
    ]:
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert s.litellm_base_url == "http://litellm:4000"
    assert s.default_chat_model == "ollama/llama3.1"
    assert s.llm_completion_timeout_seconds == 30.0
    assert s.litellm_master_key is None
```

- [ ] **Step 2: Run to verify it fails**

Run: `$DC exec api pytest tests/test_settings_llm.py -v`
Expected: FAIL with `AttributeError: 'Settings' object has no attribute 'default_chat_model'`

- [ ] **Step 3: Edit `apps/api/app/core/config.py`**

Replace the line:

```python
    litellm_base_url: str = "http://litellm:4000"
```
with:
```python
    litellm_base_url: str = "http://litellm:4000"
    litellm_master_key: str | None = None
    default_chat_model: str = "ollama/llama3.1"
    llm_completion_timeout_seconds: float = 30.0
```

- [ ] **Step 4: Run to verify it passes**

Run: `$DC exec api pytest tests/test_settings_llm.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/core/config.py apps/api/tests/test_settings_llm.py
git commit -m "M11(api): bind LiteLLM completion settings"
```

---

### Task 17: Wire the worker

**Files:**
- Modify: `apps/api/app/workers/normalization_tasks.py`

- [ ] **Step 1: Add the import**

Near the other package imports at the top of `normalization_tasks.py`, add:

```python
from jobfitengine_llm_gateway import LiteLLMCompletionClient
```

- [ ] **Step 2: Wrap the pipeline construction in the client context**

Replace the block (around lines 110-117):

```python
            pipeline = NormalizationPipeline(
                normalizer_version=normalizer_version,
                enum_fuzzy_defaults=EnumFuzzyDefaults(
                    max_l_dist=settings.fuzzy_enum_max_dist,
                    min_length=settings.fuzzy_min_length,
                ),
            )
            nv = pipeline.run(envelope=envelope, config=configs[portal.portal_id])
```
with:
```python
            with LiteLLMCompletionClient(
                base_url=settings.litellm_base_url,
                api_key=settings.litellm_master_key,
                timeout_seconds=settings.llm_completion_timeout_seconds,
            ) as completion_client:
                pipeline = NormalizationPipeline(
                    normalizer_version=normalizer_version,
                    enum_fuzzy_defaults=EnumFuzzyDefaults(
                        max_l_dist=settings.fuzzy_enum_max_dist,
                        min_length=settings.fuzzy_min_length,
                    ),
                    completion_client=completion_client,
                    completion_model=settings.default_chat_model,
                )
                nv = pipeline.run(envelope=envelope, config=configs[portal.portal_id])
```

- [ ] **Step 3: Run the existing worker tests (no regressions)**

Run: `$DC exec api pytest tests/test_normalization_tasks.py -v`
Expected: PASS — constructing the client only creates an `httpx.Client` (no network); configs without an `llm` strategy never call it.

- [ ] **Step 4: Commit**

```bash
git add apps/api/app/workers/normalization_tasks.py
git commit -m "M11(api): inject LiteLLM completion client in normalization worker"
```

---

### Task 18: Docs, env, and full green

**Files:**
- Modify: `.env-example`
- Modify: `config/portals-yml-reference.md`
- Modify: `packages/normalization/README.md`

- [ ] **Step 1: `.env-example`** — under the `# LLM gateway` block (after `DEFAULT_CHAT_MODEL=...`), add:

```bash
# Per-call timeout for the normalization LLM extractor (seconds)
LLM_COMPLETION_TIMEOUT_SECONDS=30
```

- [ ] **Step 2: `config/portals-yml-reference.md`** — add a section documenting the `llm` strategy:

```markdown
### `llm` strategy

Calls the LLM completion gateway with a **versioned prompt** and stores the raw
text response. Canonicalize it with a downstream `enum_mapping` step.

| Key | Required | Meaning |
|---|---|---|
| `prompt_key` | yes | Path of a prompt in `packages/ai/.../prompts/library` (e.g. `normalization/work_from_anywhere`). |
| `timeout_seconds` | no | Per-call timeout override. |

The prompt declares its `input_vars` (e.g. `extracted.description_plain`); each
must be produced by an **earlier** field in the config (the pipeline runs fields
in declaration order). A blank input or any gateway error makes the strategy fall
through. Inline `prompt:` text is no longer supported — prompts are versioned in
`packages/ai`.

Example (work-from-anywhere):

```yaml
description_plain:
  - strategy: html_to_text
    path: raw.description_html
work_from_anywhere_raw:
  - strategy: llm
    prompt_key: normalization/work_from_anywhere
work_from_anywhere:
  - strategy: enum_mapping
    path: extracted.work_from_anywhere_raw
    mapping:
      "Not it does not": none
      "Yes unrestricted": unlimited
      "Yes with restrictions": capped
      # "Can not tell" intentionally unmapped -> NULL
```
```

- [ ] **Step 3: `packages/normalization/README.md`** — add a short note that the `llm`
strategy is implemented (prompt-key based, gateway-injected, falls through when
unconfigured) and that all `job_versions` canonical fields are now producible via
the coercion registry in `normalizers/coerce.py`.

- [ ] **Step 4: Run the full package + api test suites**

Run: `$DC exec -w /packages/llm_gateway api python -m pytest -q`
Run: `$DC exec -w /packages/ai api python -m pytest -q`
Run: `$DC exec -w /packages/normalization api python -m pytest -q`
Run: `$DC exec api pytest -q`
Expected: all PASS.

- [ ] **Step 5: Lint**

Run: `make lint-llm-gateway lint-ai lint-normalization`
Run: `$DC exec api ruff check . && $DC exec api mypy app`
Expected: clean. Fix any findings (e.g., import ordering) before committing.

- [ ] **Step 6: Commit**

```bash
git add .env-example config/portals-yml-reference.md packages/normalization/README.md
git commit -m "M11: docs + env for the llm extractor and completion gateway"
```

---

## Final verification

- [ ] **Rebuild the image** so the new editable installs persist in fresh builds:

Run: `make dev-build`
Then: `make test`
Expected: full suite green (api, web, all packages).

- [ ] **Confirm no migration is needed:** `git diff --stat main -- apps/api/alembic` shows no new migration (every `job_versions` column already exists from `0002_canonical_schema.py`).

---

## Self-review notes (author)

- **Spec coverage:** Phase 1 → gateway (§1); Phase 2 → prompts (§2); Phase 3 → coercion + wiring (§4, §5); Phase 4 → config (§3 contract), extractor (§6), Settings (§7), worker (§8), docs (§9). Error-handling table → Task 14 tests. Security (no PII logging) → `test_prompt_text_is_never_logged`.
- **Deviation from spec:** `extractors/llm.py` catches `LLMGatewayError` (runtime import) rather than treating the gateway as typing-only, so failures are caught precisely and bugs still surface; this makes `jobfitengine-llm-gateway` a runtime dep of `normalization` (declared in Task 13). Recorded here intentionally.
- **Deviation from spec:** the worked WFA example is documented in `portals-yml-reference.md` and exercised by `test_pipeline_llm_e2e.py` rather than added to `config/portals.example.yml`, to avoid perturbing the per-portal golden fixtures. Recorded intentionally.
- **Type consistency:** `complete_text(*, model, prompt, timeout_seconds=None) -> str` is identical across `base.py`, `fake.py`, `litellm.py`, the extractor call, and tests. `CANONICAL_FIELD_COERCERS` keys match the 11 contract fields and the `run()` constructor additions.
