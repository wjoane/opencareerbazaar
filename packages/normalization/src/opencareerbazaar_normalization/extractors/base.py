"""Protocols + value types shared by every extractor strategy.

Extractors are pure functions of (raw envelope, source-trace, strategy config).
They return ``ExtractionResult`` carrying the raw value, the strategy
identifier, and the source-path string for provenance. Normalization,
validation, and persistence are downstream concerns.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from opencareerbazaar_shared.mapping import extract as _ingestion_extract

from ..config import FieldStrategy


@dataclass(slots=True)
class ExtractorContext:
    raw: dict[str, Any]
    envelope: dict[str, Any]
    extracted: dict[str, Any] = field(default_factory=dict)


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


def _resolve_path(path: str, ctx: ExtractorContext) -> Any:
    """Resolve a dotted path against either the envelope or already-extracted fields.

    Paths starting with ``"extracted."`` walk through ``ctx.extracted``;
    every other path delegates to the ingestion package's restricted
    dot-path resolver against the envelope. Missing keys, empty suffixes,
    and traversal through non-dicts all return ``None`` so each extractor
    can apply its own type-check / error-message conventions.
    """
    if path.startswith("extracted."):
        rest = path.removeprefix("extracted.")
        if not rest:
            return None
        node: Any = ctx.extracted
        for segment in rest.split("."):
            if not isinstance(node, dict) or segment not in node:
                return None
            node = node[segment]
        return node
    return _ingestion_extract(ctx.envelope, path)
