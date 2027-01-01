"""Process-wide configuration and the loguru -> LogSink bridge."""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from loguru import logger as _loguru

if TYPE_CHECKING:
    from loguru import Record

from .file_sink import FileLogSink
from .formatter import LineFormatter
from .levels import LogLevel
from .record import LogRecord
from .sink import LogSink

_LEVEL_VAR = re.compile(r"^LOG_([A-Z0-9]+)_LEVEL$")


@dataclass(frozen=True)
class LoggingConfig:
    level: LogLevel = LogLevel.INFO
    component_levels: Mapping[str, LogLevel] = field(default_factory=dict)
    log_dir: Path = field(default_factory=lambda: Path("logs"))

    def resolve(self, component: str) -> LogLevel:
        return self.component_levels.get(component, self.level)


_lock = threading.Lock()
_config = LoggingConfig()
_sink: LogSink = FileLogSink(_config.log_dir, LineFormatter())
_configured = False


def component_levels_from_env(env: Mapping[str, str]) -> dict[str, str]:
    """Extract {component: level-string} from LOG_<COMPONENT>_LEVEL vars."""
    out: dict[str, str] = {}
    for key, value in env.items():
        match = _LEVEL_VAR.match(key)
        if match is not None:
            out[match.group(1).lower()] = value
    return out


def _ensure_levels() -> None:
    for name, severity in (("WARN", LogLevel.WARN.value), ("FATAL", LogLevel.FATAL.value)):
        try:
            _loguru.level(name)
        except ValueError:
            _loguru.level(name, no=severity)


def _filter(record: Record) -> bool:
    component = record["extra"].get("component", "general")
    return record["level"].no >= int(_config.resolve(component))


def _bridge(message: Any) -> None:
    record = message.record
    extra = record["extra"]
    component = extra.get("component", "general")
    exc = extra.get("exc") if _config.resolve(component) is LogLevel.TRACE else None
    _sink.emit(
        LogRecord(
            timestamp=record["time"],
            level=LogLevel[record["level"].name],
            component=component,
            domain=extra.get("domain", "general"),
            message=record["message"],
            context=extra.get("context") or {},
            correlation_id=extra.get("correlationId"),
            exc=exc,
        )
    )


def configure(
    *,
    level: str | LogLevel = "INFO",
    component_levels: Mapping[str, str | LogLevel] | None = None,
    log_dir: str | Path = "logs",
    sink: LogSink | None = None,
) -> None:
    """Install the logging pipeline. Safe to call repeatedly (replaces handlers)."""
    global _config, _sink, _configured
    with _lock:
        _ensure_levels()
        global_level = LogLevel.parse(level, LogLevel.INFO)
        resolved = {
            comp: LogLevel.parse(value, global_level)
            for comp, value in (component_levels or {}).items()
        }
        _config = LoggingConfig(global_level, resolved, Path(log_dir))
        _sink = sink if sink is not None else FileLogSink(_config.log_dir, LineFormatter())
        _loguru.remove()
        _loguru.add(_bridge, level="TRACE", format="{message}", filter=_filter, catch=True)
        _configured = True


def configure_from_env(env: Mapping[str, str] | None = None) -> None:
    resolved_env = os.environ if env is None else env
    configure(
        level=resolved_env.get("LOG_LEVEL", "INFO"),
        component_levels=component_levels_from_env(resolved_env),
        log_dir=resolved_env.get("LOG_DIR", "logs"),
    )


def ensure_configured() -> None:
    """Lazily apply env-based config the first time anything logs without explicit setup."""
    if not _configured:
        configure_from_env()
