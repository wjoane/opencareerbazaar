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
