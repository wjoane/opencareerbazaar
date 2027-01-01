"""String cleanup transformer: deterministic whitespace + invisible-char removal."""

from __future__ import annotations

import re
import unicodedata

from opencareerbazaar_shared.logging import get_logger
from opencareerbazaar_shared.text import (
    collapse_blank_lines,
    collapse_inline_whitespace,
    repair_mojibake,
)

_log = get_logger("normalization")

# ZWSP (U+200B), ZWNJ (U+200C), ZWJ (U+200D), BOM (U+FEFF), soft hyphen (U+00AD).
_INVISIBLE_RE = re.compile("[​‌‍﻿­]")


def clean_string(value: str | None) -> str | None:
    if value is None:
        return None
    text = unicodedata.normalize("NFC", repair_mojibake(value))
    text = _INVISIBLE_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = collapse_inline_whitespace(text)
    text = collapse_blank_lines(text)
    result: str = text.strip()
    if result != value:
        _log.trace("string cleaned", before=value[:120], after=result[:120])
    return result
