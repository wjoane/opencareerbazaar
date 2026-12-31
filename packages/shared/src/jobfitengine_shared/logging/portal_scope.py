"""The portal currently being worked on, stored in a ContextVar."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

GENERAL_DOMAIN = "general"

_current_domain: ContextVar[str] = ContextVar("jfe_log_domain", default=GENERAL_DOMAIN)


def current_domain() -> str:
    return _current_domain.get()


@contextmanager
def portal_log_scope(portal_id: str) -> Iterator[None]:
    """Route loggers created without a domain to ``portal_id`` inside the block."""
    token = _current_domain.set(portal_id)
    try:
        yield
    finally:
        _current_domain.reset(token)
