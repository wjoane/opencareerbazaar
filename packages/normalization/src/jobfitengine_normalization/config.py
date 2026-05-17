"""Per-portal field-mapping config loader.

Reads ``config/portals.example.yml`` (the same file the ingestion package
loads) and extracts the optional ``normalization:`` block from each portal
entry. Portals without a ``normalization`` block are silently skipped
(they're not yet wired up for normalization).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .enums import ExtractionStrategy


class ConfigValidationError(ValueError):
    """Raised when a per-portal normalization config fails validation."""


class FieldStrategy(BaseModel):
    """One ordered fallback for a target field."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy: str
    path: str | None = None
    pattern: str | None = None
    value: Any = None
    prompt: str | None = None
    timeout_seconds: float | None = None

    @field_validator("strategy")
    @classmethod
    def _strategy_known(cls, v: str) -> str:
        if v not in {s.value for s in ExtractionStrategy}:
            raise ValueError(
                f"unknown strategy {v!r}; allowed: "
                f"{sorted(s.value for s in ExtractionStrategy)}"
            )
        return v


class LLMNormalizationConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    prompt_key: str
    timeout_seconds: float = 10.0
    max_retries: int = 2


class FieldMappingConfig(BaseModel):
    """Per-portal normalization rules."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fields: dict[str, list[FieldStrategy]] = Field(default_factory=dict)
    enum_mappings: dict[str, dict[str, str]] = Field(default_factory=dict)
    llm: LLMNormalizationConfig | None = None


def load_normalization_configs(path: str | Path) -> dict[str, FieldMappingConfig]:
    """Return ``{portal_id: FieldMappingConfig}`` for every portal that has one."""

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "portals" not in data:
        raise ConfigValidationError(f"{path}: missing 'portals' key")

    out: dict[str, FieldMappingConfig] = {}
    for entry in data["portals"]:
        portal_id = entry.get("id")
        if not portal_id:
            raise ConfigValidationError(f"portal entry missing 'id': {entry!r}")
        block = entry.get("normalization")
        if block is None:
            continue
        try:
            out[portal_id] = FieldMappingConfig.model_validate(block)
        except ValidationError as exc:
            raise ConfigValidationError(
                f"invalid normalization block for portal {portal_id!r}: {exc}"
            ) from exc
    return out
