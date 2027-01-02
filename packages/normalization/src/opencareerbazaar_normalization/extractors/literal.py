"""Literal extractor: returns the configured value verbatim."""

from __future__ import annotations

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class LiteralExtractor:
    name = "literal"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:  # noqa: ARG002
        return ExtractionResult(
            found=True,
            raw_value=spec.value,
            strategy=self.name,
            source_path="<literal>",
        )
