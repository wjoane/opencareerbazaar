"""Enum-mapping extractor: maps source-specific strings into canonical enum values.

Mappings come from the per-portal config (``enum_mappings.<field>:
{source_value: canonical_value}``). The extractor is instantiated *with*
the relevant mappings per field - the pipeline builds one instance per
target field.

Matching is case-insensitive with optional fuzzy fallback via rapidfuzz.
"""

from __future__ import annotations

from rapidfuzz import fuzz, process

from jobfitengine_ingestion.mapping import extract as _extract_path

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class EnumMappingExtractor:
    name = "enum_mapping"

    def __init__(self, mappings: dict[str, str], fuzzy_threshold: int = 90) -> None:
        self._exact = {src.lower(): canonical for src, canonical in mappings.items()}
        self._choices = list(self._exact.keys())
        self._fuzzy_threshold = fuzzy_threshold

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="enum_mapping strategy requires 'path'")
        raw = _extract_path(ctx.envelope, spec.path)
        if raw is None:
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)
        if not isinstance(raw, str):
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path,
                                    error=f"enum_mapping expects str at {spec.path!r}, "
                                          f"got {type(raw).__name__}")

        candidate = raw.strip().lower()
        if candidate in self._exact:
            return ExtractionResult(
                found=True, raw_value=self._exact[candidate], strategy=self.name,
                source_path=f"enum_mapping[exact]:{spec.path}",
            )
        if not self._choices:
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)
        match = process.extractOne(candidate, self._choices, scorer=fuzz.ratio)
        if match is None or match[1] < self._fuzzy_threshold:
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=f"enum_mapping:{spec.path}")
        return ExtractionResult(
            found=True, raw_value=self._exact[match[0]], strategy=self.name,
            source_path=f"enum_mapping[fuzzy:{match[1]}]:{spec.path}",
        )
