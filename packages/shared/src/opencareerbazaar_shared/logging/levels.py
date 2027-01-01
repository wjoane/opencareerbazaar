"""The six log levels, with severities aligned to loguru's numeric scale."""

from __future__ import annotations

from enum import IntEnum


class LogLevel(IntEnum):
    TRACE = 5
    DEBUG = 10
    INFO = 20
    WARN = 30
    ERROR = 40
    FATAL = 50

    @classmethod
    def parse(cls, value: "str | LogLevel | None", default: "LogLevel") -> "LogLevel":
        """Case-insensitive parse; unknown/None falls back to ``default``."""
        if isinstance(value, LogLevel):
            return value
        try:
            return cls[str(value).strip().upper()]
        except KeyError:
            return default
