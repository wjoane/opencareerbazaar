"""Deterministic extraction + normalization for raw scraped job listings."""

from __future__ import annotations

from .config import (
    ConfigValidationError,
    EnhancementConfig,
    FieldMappingConfig,
    FieldStrategy,
    load_enhancement_configs,
    load_normalization_configs,
)
from .contracts import (
    NormalizedCompany,
    NormalizedJobVersion,
    NormalizedLanguage,
    NormalizedLocation,
)
from .detection_fields import DetectionFields, extract_detection_fields
from .enhancement.pipeline import EnhancementPipeline, EnhancementResult
from .enums import NormalizationStatus
from .extractors.enum_fuzzy import EnumFuzzyDefaults
from .pipeline import NormalizationPipeline

__all__ = [
    "ConfigValidationError",
    "DetectionFields", "extract_detection_fields",
    "EnhancementConfig", "FieldMappingConfig", "FieldStrategy",
    "EnumFuzzyDefaults",
    "load_enhancement_configs", "load_normalization_configs",
    "NormalizationStatus",
    "NormalizedCompany", "NormalizedJobVersion",
    "NormalizedLanguage", "NormalizedLocation",
    "NormalizationPipeline",
    "EnhancementPipeline", "EnhancementResult",
]
