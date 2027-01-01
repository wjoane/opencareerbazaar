"""Render a LogRecord as one plain-text line (+ a Stack trace block when exc is set)."""

from __future__ import annotations

import traceback
from typing import Any

from .record import LogRecord
from .redaction import sanitize_text

_QUOTE_CHARS = frozenset(' ,]="\r\n')


def _render_value(value: Any) -> str:
    text = str(value)
    if any(char in _QUOTE_CHARS for char in text):
        text = text.replace("\\", "\\\\").replace('"', '\\"')
        text = text.replace("\r", "\\r").replace("\n", "\\n")
        return f'"{text}"'
    return text


def _render_context(context: Any) -> str:
    if not context:
        return ""
    body = ", ".join(f"{key}={_render_value(value)}" for key, value in context.items())
    return f" [{body}]"


class LineFormatter:
    """Produces the documented single-line format; multi-line only for stack traces."""

    def format(self, record: LogRecord) -> str:
        millis = record.timestamp.microsecond // 1000
        timestamp = record.timestamp.strftime("%Y-%m-%dT%H:%M:%S.") + f"{millis:03d}"
        correlation = f"[{record.correlation_id}] " if record.correlation_id else ""
        line = (
            f"{timestamp} {record.level.name:<8} "
            f"{correlation}{record.message}{_render_context(record.context)}"
        )
        if record.exc is not None:
            tb = sanitize_text(
                "".join(
                    traceback.format_exception(
                        type(record.exc), record.exc, record.exc.__traceback__
                    )
                )
            )
            line = f"{line}\nStack trace:\n{tb.rstrip(chr(10))}"
        return line
