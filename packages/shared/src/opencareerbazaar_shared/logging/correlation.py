"""Per-request / per-task correlation id stored in a ContextVar."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token

_correlation_id: ContextVar[str | None] = ContextVar("ocb_correlation_id", default=None)


def set_correlation_id(value: str | None) -> Token[str | None]:
    return _correlation_id.set(value)


def get_correlation_id() -> str | None:
    return _correlation_id.get()


def clear_correlation_id(token: Token[str | None] | None = None) -> None:
    if token is not None:
        _correlation_id.reset(token)
    else:
        _correlation_id.set(None)


@contextmanager
def correlation_context(value: str | None = None) -> Iterator[str]:
    cid = value or uuid.uuid4().hex[:8]
    token = _correlation_id.set(cid)
    try:
        yield cid
    finally:
        _correlation_id.reset(token)
