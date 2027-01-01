"""Deterministic extraction + normalization for raw scraped job listings."""

from __future__ import annotations

from .config import (
    ConfigValidationError,
    FieldMappingConfig,
    FieldStrategy,
    load_normalization_configs,
)
from .contracts import (
    ExtractionError,
    NormalizedCompany,
    NormalizedJobVersion,
    NormalizedLanguage,
    NormalizedLocation,
)
from .detection_fields import DetectionFields, extract_detection_fields
from .enums import NormalizationStatus
from .extractors.base import ExtractorContext
from .extractors.enum_fuzzy import EnumFuzzyDefaults
from .extractors.jsonpath import JsonPathExtractor
from .normalizers.coerce import ENHANCEMENT_FIELD_COERCERS
from .pipeline import NormalizationPipeline
from .valueutils import is_blank, shorten

__all__ = [
    "ConfigValidationError",
    "DetectionFields",
    "extract_detection_fields",
    "ENHANCEMENT_FIELD_COERCERS",
    "EnumFuzzyDefaults",
    "ExtractionError",
    "ExtractorContext",
    "FieldMappingConfig",
    "FieldStrategy",
    "JsonPathExtractor",
    "load_normalization_configs",
    "NormalizationStatus",
    "NormalizedCompany",
    "NormalizedJobVersion",
    "NormalizedLanguage",
    "NormalizedLocation",
    "NormalizationPipeline",
    "is_blank",
    "shorten",
]
