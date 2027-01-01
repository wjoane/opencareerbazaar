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


def is_transient(err: LLMGatewayError) -> bool:
    """A gateway failure worth a retry: transport/timeout (no status) or 5xx/429/408.

    Permanent client errors (most 4xx) are not retryable; callers swallow
    them instead of burning retries.
    """
    status = err.provider_status
    if status is None:
        return True
    return status in (408, 429) or status >= 500


__all__ = ["CompletionError", "LLMGatewayError", "is_transient"]
