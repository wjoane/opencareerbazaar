"""Enum-mapping extractor: maps source-specific strings into canonical enum values.

Mappings come from the per-portal config (``enum_mappings.<field>:
{source_value: canonical_value}``). The extractor is instantiated *with*
the relevant mappings per field - the pipeline builds one instance per
target field.

Matching is case-insensitive with optional fuzzy fallback via rapidfuzz.
"""

from __future__ import annotations

from rapidfuzz import fuzz, process

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext, _resolve_path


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

        raw = _resolve_path(spec.path, ctx)
        found = False
        raw_value: str | None = None
        source_path = spec.path
        error: str | None = None

        if raw is None:
            pass
        elif not isinstance(raw, str):
            error = (
                f"enum_mapping expects str at {spec.path!r}, "
                f"got {type(raw).__name__}"
            )
        else:
            candidate = raw.strip().lower()
            if candidate in self._exact:
                found = True
                raw_value = self._exact[candidate]
                source_path = f"enum_mapping[exact]:{spec.path}"
            elif self._choices:
                match = process.extractOne(candidate, self._choices, scorer=fuzz.ratio)
                source_path = f"enum_mapping:{spec.path}"
                if match is not None and match[1] >= self._fuzzy_threshold:
                    found = True
                    raw_value = self._exact[match[0]]
                    source_path = f"enum_mapping[fuzzy:{match[1]}]:{spec.path}"

        return ExtractionResult(
            found=found,
            raw_value=raw_value,
            strategy=self.name,
            source_path=source_path,
            error=error,
        )
