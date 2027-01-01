"""Internal LLM gateway abstraction for OpenCareerBazaar (completion surface).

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
from .errors import CompletionError, LLMGatewayError, is_transient

__all__ = [
    "CompletionClient",
    "CompletionError",
    "CompletionRequest",
    "CompletionResponse",
    "DeterministicFakeCompletionClient",
    "LLMGatewayError",
    "LiteLLMCompletionClient",
    "is_transient",
]
