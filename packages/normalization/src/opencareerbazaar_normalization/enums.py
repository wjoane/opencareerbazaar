"""Normalization pipeline state enums.

These describe how the normalization pipeline ran, not the canonical job
domain. The canonical job-domain vocabulary lives in
``opencareerbazaar_shared.enums``.

NULL is the only "unknown / missing" value - no enum carries an
``unspecified`` sentinel.
"""

from __future__ import annotations

from enum import StrEnum


class NormalizationStatus(StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class ExtractionStrategy(StrEnum):
    JSONPATH = "jsonpath"
    JMESPATH = "jmespath"
    HTML_TO_MARKDOWN = "html_to_markdown"
    HTML_TO_TEXT = "html_to_text"
    REGEX = "regex"
    CSS_SELECTOR = "css_selector"
    XPATH = "xpath"
    ENUM_MAPPING = "enum_mapping"
    HEURISTIC = "heuristic"
    LLM = "llm"
    LITERAL = "literal"


class ValidationStatus(StrEnum):
    VALID = "valid"
    INVALID = "invalid"
    MISSING = "missing"
    SKIPPED = "skipped"
