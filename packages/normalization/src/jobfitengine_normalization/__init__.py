"""Deterministic extraction + normalization for raw scraped job listings."""

from __future__ import annotations

from .config import FieldMappingConfig, FieldStrategy, load_normalization_configs
from .contracts import (
    NormalizedCompany,
    NormalizedJobVersion,
    NormalizedLanguage,
    NormalizedLocation,
)
from .pipeline import NormalizationPipeline

__all__ = [
    "FieldMappingConfig", "FieldStrategy", "load_normalization_configs",
    "NormalizedCompany", "NormalizedJobVersion",
    "NormalizedLanguage", "NormalizedLocation",
    "NormalizationPipeline",
]
