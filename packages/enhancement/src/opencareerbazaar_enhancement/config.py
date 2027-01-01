"""Per-portal enhancement config loader.

Enhancement runs on merged job clusters. Each portal can define its own
``enhancement:`` block to control which fields are enhanced. A portal
without an enhancement block disables enhancement for its jobs
(enhancer jobs are marked SKIPPED).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from opencareerbazaar_ai.prompts import PromptError, get_prompt
from opencareerbazaar_normalization import ConfigValidationError, ENHANCEMENT_FIELD_COERCERS
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator


def _has_prompt(key: str) -> bool:
    """True if a prompt with ``key`` exists in the ai prompt library."""
    try:
        get_prompt(key)
    except PromptError:
        return False
    return True


# Coercible job_versions-only intermediates that never reach the merged
# cluster record (normalization turns ``skills_raw`` into ``skills``), so they
# cannot be enhanced post-dedup.
_NON_CLUSTER_FIELDS = frozenset({"skills_raw"})


class EnhancementConfig(BaseModel):
    """Global config for the single-call LLM enhancement step.

    ``fields`` lists the canonical cluster fields the generic enhancement call
    may fill. Each must be coercible (a key in ``ENHANCEMENT_FIELD_COERCERS``)
    and have a ``normalization/<field>`` prompt the composer can draw its
    instruction from.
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
        unknown = [
            f for f in v
            if f not in ENHANCEMENT_FIELD_COERCERS or f in _NON_CLUSTER_FIELDS
        ]
        if unknown:
            raise ValueError(
                f"unknown or non-cluster enhancement field(s) {unknown}; allowed: "
                f"{sorted(set(ENHANCEMENT_FIELD_COERCERS) - _NON_CLUSTER_FIELDS)}"
            )
        without_prompt = [f for f in v if not _has_prompt(f"normalization/{f}")]
        if without_prompt:
            raise ValueError(
                f"enhancement field(s) {without_prompt} have no 'normalization/<field>' "
                f"prompt for the composer to draw instructions from"
            )
        return v


def _load_portal_block(path: str, portal_id: str) -> EnhancementConfig | None:
    """Load enhancement config for a specific portal from portals.yml."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ConfigValidationError(f"{path}: not a mapping document")

    portals = data.get("portals", [])
    if not isinstance(portals, list):
        raise ConfigValidationError(f"{path}: 'portals' must be a list")

    for portal in portals:
        if not isinstance(portal, dict):
            continue
        if portal.get("id") == portal_id:
            block = portal.get("enhancement")
            if block is None:
                return None
            try:
                return EnhancementConfig.model_validate(block)
            except ValidationError as exc:
                raise ConfigValidationError(
                    f"invalid enhancement block for portal {portal_id}: {exc}"
                ) from exc

    # Portal not found in config
    return None


@lru_cache(maxsize=128)
def _load_cached(path_str: str, portal_id: str, _mtime: float) -> EnhancementConfig | None:
    """Cached loader keyed by path + portal_id + mtime.

    The loader runs on a per-cluster hot path; caching avoids re-reading and
    re-validating the document (including prompt existence checks) for every
    job. The ``_mtime`` key invalidates the entry when the file changes.
    """
    return _load_portal_block(path_str, portal_id)


def load_enhancement_config(path: str | Path, portal_id: str) -> EnhancementConfig | None:
    """Return the portal-specific enhancement config, or None when absent."""
    p = Path(path)
    mtime = p.stat().st_mtime  # raises FileNotFoundError if missing (a permanent error)
    return _load_cached(str(p), portal_id, mtime)
