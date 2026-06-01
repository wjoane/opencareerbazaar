"""The ergonomic facade returned by get_logger(component, domain)."""

from __future__ import annotations

from typing import Any

from loguru import logger as _loguru

from .correlation import get_correlation_id
from .engine import ensure_configured
from .levels import LogLevel
from .redaction import redact


class Logger:
    """Bound to one (component, domain). Cheap to create; get another for a new domain."""

    __slots__ = ("_log",)

    def __init__(self, component: str, domain: str) -> None:
        self._log = _loguru.bind(component=component, domain=domain)

    def _emit(
        self, level: LogLevel, message: str, exc: BaseException | None, context: dict[str, Any]
    ) -> None:
        ensure_configured()
        ctx = dict(context)
        if exc is not None:
            ctx["error"] = f"{type(exc).__name__}: {exc}"
        ctx = redact(ctx)
        self._log.bind(
            correlationId=get_correlation_id(), context=ctx, exc=exc
        ).log(level.name, message)

    def trace(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.TRACE, message, exc, context)

    def debug(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.DEBUG, message, exc, context)

    def info(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.INFO, message, exc, context)

    def warn(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.WARN, message, exc, context)

    def error(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.ERROR, message, exc, context)

    def fatal(self, message: str, *, exc: BaseException | None = None, **context: Any) -> None:
        self._emit(LogLevel.FATAL, message, exc, context)


def get_logger(component: str, domain: str = "general") -> Logger:
    return Logger(component, domain)
