"""Structured plain-text file logging for the OpenCareerBazaar backend.

Typical use::

    from opencareerbazaar_shared.logging import get_logger
    log = get_logger("ingestion", "workew")
    log.info("scan complete", jobs=42)
"""

from __future__ import annotations

from .correlation import (
    clear_correlation_id,
    correlation_context,
    get_correlation_id,
    set_correlation_id,
)
from .engine import (
    LoggingConfig,
    component_levels_from_env,
    configure,
    configure_from_env,
)
from .file_sink import FileLogSink
from .formatter import LineFormatter
from .levels import LogLevel
from .logger import Logger, get_logger
from .portal_scope import portal_log_scope
from .record import LogRecord
from .sink import LogSink

__all__ = [
    "Logger",
    "get_logger",
    "configure",
    "configure_from_env",
    "component_levels_from_env",
    "LoggingConfig",
    "LogLevel",
    "LogSink",
    "FileLogSink",
    "LineFormatter",
    "LogRecord",
    "set_correlation_id",
    "get_correlation_id",
    "clear_correlation_id",
    "correlation_context",
    "portal_log_scope",
]
