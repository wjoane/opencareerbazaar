"""JSON path extractor.

Delegates to the ingestion package's restricted dot-path implementation
to avoid reimplementing equivalent logic. The path is rooted at the
envelope, so ``raw.title`` reaches ``envelope['raw']['title']``.
"""

from __future__ import annotations

from typing import Any

from jobfitengine_ingestion.mapping import extract as _extract_path

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class JsonPathExtractor:
    name = "jsonpath"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(
                found=False, strategy=self.name,
                error="jsonpath strategy requires 'path'",
            )
        value: Any = _extract_path(ctx.envelope, spec.path)
        return ExtractionResult(
            found=value is not None,
            raw_value=value,
            source_path=spec.path,
            strategy=self.name,
        )
