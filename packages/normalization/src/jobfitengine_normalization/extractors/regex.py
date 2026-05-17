"""Regex extractor: matches against a string field, returns the first group (or whole match)."""

from __future__ import annotations

import re

from jobfitengine_ingestion.mapping import extract as _extract_path

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class RegexExtractor:
    name = "regex"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.pattern:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="regex strategy requires 'pattern'")
        if not spec.path:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="regex strategy requires 'path' to the source string")
        haystack = _extract_path(ctx.envelope, spec.path)
        if not isinstance(haystack, str):
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=spec.path,
                                    error=f"path {spec.path!r} did not resolve to a string")
        match = re.search(spec.pattern, haystack)
        if not match:
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=f"regex:{spec.pattern} on {spec.path}")
        value = match.group(1) if match.groups() else match.group(0)
        return ExtractionResult(
            found=True, raw_value=value, strategy=self.name,
            source_path=f"regex:{spec.pattern} on {spec.path}",
        )
