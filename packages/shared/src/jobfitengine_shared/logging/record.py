"""The structured event every LogSink consumes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .levels import LogLevel


@dataclass(frozen=True, slots=True)
class LogRecord:
    timestamp: datetime
    level: LogLevel
    component: str
    domain: str
    message: str
    context: Mapping[str, Any]
    correlation_id: str | None
    exc: BaseException | None
