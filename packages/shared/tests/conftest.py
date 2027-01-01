"""Make ``import opencareerbazaar_shared`` work without ``pip install -e``."""

from __future__ import annotations

import sys
from pathlib import Path

_PKG_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_PKG_SRC) not in sys.path:
    sys.path.insert(0, str(_PKG_SRC))

import pytest  # noqa: E402

from opencareerbazaar_shared.logging.record import LogRecord  # noqa: E402
from opencareerbazaar_shared.logging.sink import LogSink  # noqa: E402


class CollectingSink(LogSink):
    """In-memory sink that records every LogRecord for assertions."""

    def __init__(self) -> None:
        self.records: list[LogRecord] = []

    def emit(self, record: LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def collecting_sink() -> CollectingSink:
    return CollectingSink()
