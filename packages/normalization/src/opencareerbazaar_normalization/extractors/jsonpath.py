"""JSON path extractor.

Reads a dotted path via :func:`._base._resolve_path`, which routes
envelope paths (``raw.title`` → ``envelope['raw']['title']``) through
the ingestion package's restricted dot-path resolver, and ``extracted.*``
paths through the per-run extracted dict on :class:`.ExtractorContext`.
"""

from __future__ import annotations

from typing import Any

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext, _resolve_path


class JsonPathExtractor:
    name = "jsonpath"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(
                found=False,
                strategy=self.name,
                error="jsonpath strategy requires 'path'",
            )
        value: Any = _resolve_path(spec.path, ctx)
        return ExtractionResult(
            found=value is not None,
            raw_value=value,
            source_path=spec.path,
            strategy=self.name,
        )
