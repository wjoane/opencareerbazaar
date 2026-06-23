"""Per-portal field-mapping config loader.

Reads ``config/portals.example.yml`` (the same file the ingestion package
loads) and extracts the optional ``normalization:`` block from each portal
entry. Portals without a ``normalization`` block are silently skipped
(they're not yet wired up for normalization).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, TypeVar

import yaml
from jobfitengine_ai.prompts import PromptError, get_prompt
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .enums import ExtractionStrategy
from .normalizers.coerce import ENHANCEMENT_FIELD_COERCERS

_PortalBlock = TypeVar("_PortalBlock", bound=BaseModel)


def _has_prompt(key: str) -> bool:
    """True if a prompt with ``key`` exists in the ai prompt library."""
    try:
        get_prompt(key)
    except PromptError:
        return False
    return True


class ConfigValidationError(ValueError):
    """Raised when a per-portal normalization config fails validation."""


class FieldStrategy(BaseModel):
    """One ordered fallback for a target field."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy: str
    path: str | None = None
    pattern: str | None = None
    value: Any = None
    prompt_key: str | None = None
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


class EnumKeyRule(BaseModel):
    """One source → canonical entry."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    canonical: str


class EnumFieldMapping(BaseModel):
    """All source→canonical mappings for one enum-mapped field."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mappings: dict[str, EnumKeyRule]

    @model_validator(mode="before")
    @classmethod
    def _accept_legacy_flat(cls, v: Any) -> Any:
        """Rewrite a flat ``{source: canonical}`` block to ``{mappings: {…}}``.

        A dict without a ``mappings`` key is treated as a legacy flat mapping
        block and promoted automatically.
        """
        if isinstance(v, dict) and "mappings" not in v:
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

    @model_validator(mode="before")
    @classmethod
    def _enum_mappings_from_inline(cls, data: Any) -> Any:
        """Build ``enum_mappings`` from inline ``mapping:`` keys on strategies.

        Enum tables are declared next to the strategy that consumes them; the
        standalone ``enum_mappings:`` block is no longer a valid input shape::

            employment_type:
              - strategy: enum_mapping
                path: raw.employment_type
                mapping:                       # exact-match table (shorthand)
                  FULL_TIME: full_time
                  Permanent: full_time

        The ``mapping:`` value accepts the full :class:`EnumFieldMapping` shape,
        so the fuzzy knobs stay reachable inline — a field-level ``fuzzy:`` block
        and per-key overrides::

            remote_policy:
              - strategy: enum_mapping
                path: raw.workplace
                mapping:
                  fuzzy: {max_l_dist: 2, min_length: 4}
                  mappings:
                    TELECOMMUTE: remote
                    Hybrid: {canonical: hybrid, fuzzy: {max_l_dist: 1}}

        ``mapping:`` is only allowed on the ``enum_mapping`` strategy. To
        canonicalize a value extracted by another strategy (e.g. ``regex``),
        chain a separate ``enum_mapping`` step that reads from
        ``extracted.<field_raw>``.

        Raises when a standalone ``enum_mappings`` block is supplied, when
        ``mapping`` appears on a non-``enum_mapping`` strategy, when one field
        carries two inline ``mapping`` tables (a field has exactly one matcher),
        or when an ``enum_mapping`` strategy has no inline table.
        """
        if not isinstance(data, dict):
            return data
        if "enum_mappings" in data:
            raise ValueError(
                "top-level 'enum_mappings' is no longer supported; declare the "
                "table inline via a 'mapping:' key on the strategy that uses it "
                "(see config/portals-yml-reference.md)"
            )
        if not isinstance(data.get("fields"), dict):
            return data

        promoted: dict[str, Any] = {}
        new_fields: dict[str, Any] = {}

        for field_name, strategies in data["fields"].items():
            if not isinstance(strategies, list):
                new_fields[field_name] = strategies
                continue
            rebuilt: list[Any] = []
            for spec in strategies:
                if not isinstance(spec, dict) or "mapping" not in spec:
                    rebuilt.append(spec)
                    continue
                if spec.get("strategy") != "enum_mapping":
                    raise ValueError(
                        f"field {field_name!r}: 'mapping' is only allowed on the "
                        f"'enum_mapping' strategy, not {spec.get('strategy')!r}; "
                        f"chain a separate 'enum_mapping' strategy to canonicalize "
                        f"the extracted value"
                    )
                if field_name in promoted:
                    raise ValueError(
                        f"field {field_name!r} declares more than one inline "
                        f"'mapping'; a field has exactly one enum table"
                    )
                promoted[field_name] = spec["mapping"]
                rebuilt.append({k: v for k, v in spec.items() if k != "mapping"})
            new_fields[field_name] = rebuilt

        for field_name, strategies in new_fields.items():
            if not isinstance(strategies, list) or field_name in promoted:
                continue
            if any(
                isinstance(spec, dict) and spec.get("strategy") == "enum_mapping"
                for spec in strategies
            ):
                raise ValueError(
                    f"field {field_name!r} uses the 'enum_mapping' strategy but "
                    f"has no inline 'mapping:' table"
                )

        if not promoted:
            return data
        return {**data, "fields": new_fields, "enum_mappings": promoted}


class EnhancementConfig(BaseModel):
    """Per-portal config for the single-call LLM enhancement step.

    ``fields`` lists the canonical fields the generic enhancement call may fill.
    Each must be coercible (a key in ``ENHANCEMENT_FIELD_COERCERS``) and have a
    ``normalization/<field>`` prompt the composer can draw its instruction from.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    prompt_key: str
    timeout_seconds: float | None = None
    fields: list[str]

    @field_validator("prompt_key")
    @classmethod
    def _scaffold_prompt_exists(cls, v: str) -> str:
        if not _has_prompt(v):
            raise ValueError(
                f"unknown enhancement scaffold prompt {v!r}; expected a prompt at "
                f"packages/ai/.../prompts/library/{v}.yaml"
            )
        return v

    @field_validator("fields")
    @classmethod
    def _fields_known_and_non_empty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("enhancement 'fields' must declare at least one field")
        unknown = [f for f in v if f not in ENHANCEMENT_FIELD_COERCERS]
        if unknown:
            raise ValueError(
                f"unknown enhancement field(s) {unknown}; allowed: "
                f"{sorted(ENHANCEMENT_FIELD_COERCERS)}"
            )
        without_prompt = [f for f in v if not _has_prompt(f"normalization/{f}")]
        if without_prompt:
            raise ValueError(
                f"enhancement field(s) {without_prompt} have no 'normalization/<field>' "
                f"prompt for the composer to draw instructions from"
            )
        return v


def _load_portal_blocks(
    path: str | Path, key: str, model: type[_PortalBlock]
) -> dict[str, _PortalBlock]:
    """Return ``{portal_id: model(...)}`` for every portal carrying a ``key`` block.

    Shared by the normalization and enhancement loaders: read the document, then
    validate each portal's optional ``key`` sub-block with ``model``. Portals
    without the block are skipped; a malformed block raises ConfigValidationError.
    """

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "portals" not in data:
        raise ConfigValidationError(f"{path}: missing 'portals' key")

    out: dict[str, _PortalBlock] = {}
    for entry in data["portals"]:
        portal_id = entry.get("id")
        if not portal_id:
            raise ConfigValidationError(f"portal entry missing 'id': {entry!r}")
        block = entry.get(key)
        if block is None:
            continue
        try:
            out[portal_id] = model.model_validate(block)
        except ValidationError as exc:
            raise ConfigValidationError(
                f"invalid {key} block for portal {portal_id!r}: {exc}"
            ) from exc
    return out


@lru_cache(maxsize=16)
def _load_portal_blocks_cached(
    path_str: str, _mtime: float, key: str, model: type[_PortalBlock]
) -> dict[str, _PortalBlock]:
    """Cached ``_load_portal_blocks`` keyed by path + mtime.

    Both loaders run on a per-version hot path; caching avoids re-reading and
    re-validating the whole portals document (including per-prompt existence
    checks) for every job. The ``_mtime`` key invalidates the entry when the
    file changes on disk.
    """
    return _load_portal_blocks(path_str, key, model)


def _load_cached(
    path: str | Path, key: str, model: type[_PortalBlock]
) -> dict[str, _PortalBlock]:
    p = Path(path)
    mtime = p.stat().st_mtime  # raises FileNotFoundError if missing (a permanent error)
    return dict(_load_portal_blocks_cached(str(p), mtime, key, model))


def load_normalization_configs(path: str | Path) -> dict[str, FieldMappingConfig]:
    """Return ``{portal_id: FieldMappingConfig}`` for every portal that has one."""
    return _load_cached(path, "normalization", FieldMappingConfig)


def load_enhancement_configs(path: str | Path) -> dict[str, EnhancementConfig]:
    """Return ``{portal_id: EnhancementConfig}`` for every portal with one."""
    return _load_cached(path, "enhancement", EnhancementConfig)
