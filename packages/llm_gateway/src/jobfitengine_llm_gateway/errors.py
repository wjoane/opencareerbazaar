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
