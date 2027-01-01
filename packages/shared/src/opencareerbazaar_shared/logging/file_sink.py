"""Filesystem sink: <root>/<component>/<domain>/<YYYY-MM-DD>.log."""

from __future__ import annotations

import re
import threading
from pathlib import Path

from .formatter import LineFormatter
from .record import LogRecord
from .sink import LogSink

_UNSAFE = re.compile(r"[^a-z0-9._-]+")


def _segment(value: str) -> str:
    cleaned = _UNSAFE.sub("-", value.strip().lower()).strip("-.")
    return cleaned or "general"


class FileLogSink(LogSink):
    """Append-writes one formatted line per record; creates directories on demand."""

    def __init__(self, root: Path | str, formatter: LineFormatter) -> None:
        self._root = Path(root)
        self._formatter = formatter
        self._lock = threading.Lock()

    def emit(self, record: LogRecord) -> None:
        path = (
            self._root
            / _segment(record.component)
            / _segment(record.domain)
            / f"{record.timestamp:%Y-%m-%d}.log"
        )
        line = self._formatter.format(record)
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
