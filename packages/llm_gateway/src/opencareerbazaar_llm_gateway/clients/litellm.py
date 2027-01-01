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
