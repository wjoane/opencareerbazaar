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
    :class:`opencareerbazaar_llm_gateway.CompletionError`.
    """

    def complete(self, request: CompletionRequest) -> CompletionResponse: ...

    def complete_text(
        self, *, model: str, prompt: str, timeout_seconds: float | None = None
    ) -> str: ...


__all__ = ["CompletionClient"]
