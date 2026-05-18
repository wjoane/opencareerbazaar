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
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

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


class EnumFieldFuzzy(BaseModel):
    """Field-level fuzzy knobs. None on a knob means 'inherit from global defaults'."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_l_dist: int | None = None
    min_length: int | None = None
    enabled: bool = True

    @field_validator("max_l_dist", "min_length")
    @classmethod
    def _non_negative(cls, v: int | None) -> int | None:
        if v is not None and v < 0:
            raise ValueError("must be >= 0")
        return v


class EnumKeyFuzzy(BaseModel):
    """Per-key override. min_length is intentionally not accepted here:
    the gate is field-level only. Use ``enabled: false`` to suppress
    fuzz on a single short key.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_l_dist: int | None = None
    enabled: bool = True

    @field_validator("max_l_dist")
    @classmethod
    def _non_negative(cls, v: int | None) -> int | None:
        if v is not None and v < 0:
            raise ValueError("must be >= 0")
        return v


class EnumKeyRule(BaseModel):
    """One source → canonical entry with optional override."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    canonical: str
    fuzzy: EnumKeyFuzzy | None = None


class EnumFieldMapping(BaseModel):
    """All mappings + field-level fuzzy defaults for one enum-mapped field."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fuzzy: EnumFieldFuzzy | None = None
    mappings: dict[str, EnumKeyRule]

    @model_validator(mode="before")
    @classmethod
    def _accept_legacy_flat(cls, v: Any) -> Any:
        """Rewrite the pre-M2.2 flat ``{source: canonical}`` form to ``{mappings: {…}}``.

        A dict without a ``mappings`` key and without a ``fuzzy`` key is treated
        as a legacy flat mapping block and promoted automatically. This keeps
        existing portals.yml files valid after the M2.2 schema change.
        """
        if isinstance(v, dict) and "mappings" not in v and "fuzzy" not in v:
            return {"mappings": v}
        return v

    @field_validator("mappings", mode="before")
    @classmethod
    def _normalize_shorthand(cls, v: Any) -> Any:
        """Rewrite `Key: canonical_string` to `Key: {canonical: canonical_string}`.

        Leaves dict-valued entries untouched. Non-dict / non-str entry
        values pass through and are flagged downstream by EnumKeyRule.
        """
        if not isinstance(v, dict):
            return v
        return {
            k: ({"canonical": entry} if isinstance(entry, str) else entry)
            for k, entry in v.items()
        }

    @field_validator("mappings")
    @classmethod
    def _non_empty(cls, v: dict[str, EnumKeyRule]) -> dict[str, EnumKeyRule]:
        if not v:
            raise ValueError("mappings must declare at least one entry")
        return v


class FieldMappingConfig(BaseModel):
    """Per-portal normalization rules."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fields: dict[str, list[FieldStrategy]] = Field(default_factory=dict)
    enum_mappings: dict[str, EnumFieldMapping] = Field(default_factory=dict)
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
