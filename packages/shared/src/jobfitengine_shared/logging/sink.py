"""The swappable target interface. Only FileLogSink is implemented today."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .record import LogRecord


class LogSink(ABC):
    """A destination for log records (filesystem, terminal, remote, bucket, ...)."""

    @abstractmethod
    def emit(self, record: LogRecord) -> None:
        """Write one record to the target."""

    def close(self) -> None:
        """Release any held resources. Default: nothing to release."""
