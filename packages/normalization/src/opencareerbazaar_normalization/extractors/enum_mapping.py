"""Enum-mapping extractor: thin shim over EnumFuzzyMatcher.

Mappings come from the strategy's inline ``mapping:`` table, which the config
loader resolves into the per-portal ``enum_mappings.<field>`` matcher source.
The pipeline builds one EnumFuzzyMatcher per field and hands it to one
EnumMappingExtractor instance.
"""

from __future__ import annotations

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext, _resolve_path
from .enum_fuzzy import EnumFuzzyMatcher


class EnumMappingExtractor:
    name = "enum_mapping"

    def __init__(self, matcher: EnumFuzzyMatcher) -> None:
        self._matcher = matcher

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(
                found=False,
                strategy=self.name,
                error="enum_mapping strategy requires 'path'",
            )
        raw = _resolve_path(spec.path, ctx)
        if raw is None:
            return ExtractionResult(
                found=False,
                strategy=self.name,
                source_path=spec.path,
            )
        if not isinstance(raw, str):
            return ExtractionResult(
                found=False,
                strategy=self.name,
                source_path=spec.path,
                error=(f"enum_mapping expects str at {spec.path!r}, got {type(raw).__name__}"),
            )
        match = self._matcher.match(raw)
        if match is None:
            return ExtractionResult(
                found=False,
                strategy=self.name,
                source_path=f"enum_mapping:{spec.path}",
            )
        suffix = "exact" if match.mode == "exact" else f"fuzzy:dist={match.distance}"
        return ExtractionResult(
            found=True,
            raw_value=match.canonical,
            strategy=self.name,
            source_path=f"enum_mapping[{suffix}]:{spec.path}",
        )
