"""Protocols + value types shared by every extractor strategy.

Extractors are pure functions of (raw envelope, source-trace, strategy config).
They return ``ExtractionResult`` carrying the raw value, the strategy
identifier, and the source-path string for provenance. Normalization,
validation, and persistence are downstream concerns.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from ..config import FieldStrategy


@dataclass(frozen=True, slots=True)
class ExtractorContext:
    raw: dict[str, Any]
    envelope: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    found: bool
    raw_value: Any = None
    source_path: str | None = None
    strategy: str = ""
    error: str | None = None


class ExtractorStrategy(Protocol):
    """Interface every concrete extractor implements."""

    name: str

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult: ...
