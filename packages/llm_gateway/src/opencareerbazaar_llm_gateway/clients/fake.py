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

    def __enter__(self) -> "DeterministicFakeCompletionClient":
        return self

    def __exit__(self, *_: object) -> None:
        return None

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
