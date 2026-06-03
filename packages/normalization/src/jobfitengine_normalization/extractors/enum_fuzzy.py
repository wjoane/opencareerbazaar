"""Fuzzy enum matching engine.

Builds an immutable list of resolved per-key rules from a configured
EnumFieldMapping plus a global EnumFuzzyDefaults, then answers
match queries with case-insensitive exact lookup followed by a
length-gated fuzzy pass via rapidfuzz Levenshtein distance.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from jobfitengine_shared.fuzzy import (
    DEFAULT_MAX_EDIT_DISTANCE,
    DEFAULT_MIN_LENGTH,
    ENUM_FUZZY_CONFIG,
    FuzzyStringMatcher,
    bounded_distance,
)

from jobfitengine_shared.logging import get_logger

from ..config import EnumFieldMapping

_log = get_logger("normalization", "general")

_MATCHER = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)


@dataclass(frozen=True, slots=True)
class EnumFuzzyDefaults:
    """Global defaults for fuzzy enum matching. Pipeline-wide.

    The normalization package is env-free; the API layer
    (apps/api/app/core/config.py) reads NORMALIZATION_FUZZY_MAX_L_DIST
    and NORMALIZATION_FUZZY_MIN_LENGTH and constructs this value object
    when building the pipeline.
    """

    max_l_dist: int = DEFAULT_MAX_EDIT_DISTANCE
    min_length: int = DEFAULT_MIN_LENGTH

    def __post_init__(self) -> None:
        if self.max_l_dist < 0 or self.min_length < 0:
            raise ValueError(
                f"EnumFuzzyDefaults values must be >= 0, got "
                f"max_l_dist={self.max_l_dist}, min_length={self.min_length}"
            )


@dataclass(frozen=True, slots=True)
class _ResolvedRule:
    source_normalized: str
    source_original: str
    canonical: str
    max_l_dist: int
    fuzzy_enabled: bool


@dataclass(frozen=True, slots=True)
class MatchResult:
    canonical: str
    source_key: str
    mode: Literal["exact", "fuzzy"]
    distance: int


def _resolve_rules(
    field: EnumFieldMapping, defaults: EnumFuzzyDefaults,
) -> list[_ResolvedRule]:
    """Bake field-default + per-key override + global default into one tuple per rule.

    Raises ``ValueError`` when two source keys normalize to the same string —
    a configuration error that would otherwise silently drop one mapping.
    """
    field_max_l_dist = (
        field.fuzzy.max_l_dist if (field.fuzzy and field.fuzzy.max_l_dist is not None)
        else defaults.max_l_dist
    )
    field_enabled = field.fuzzy.enabled if field.fuzzy else True

    seen: dict[str, str] = {}  # normalized key -> original source
    rules: list[_ResolvedRule] = []
    for source, rule in field.mappings.items():
        normalized = _MATCHER.normalize(source)
        if normalized in seen:
            raise ValueError(
                f"Source keys {seen[normalized]!r} and {source!r} both normalize to "
                f"{normalized!r}; deduplicate or disambiguate the mapping."
            )
        seen[normalized] = source
        key_max_l_dist = (
            rule.fuzzy.max_l_dist if (rule.fuzzy and rule.fuzzy.max_l_dist is not None)
            else field_max_l_dist
        )
        key_enabled = rule.fuzzy.enabled if rule.fuzzy else True
        rules.append(_ResolvedRule(
            source_normalized=normalized,
            source_original=source,
            canonical=rule.canonical,
            max_l_dist=key_max_l_dist,
            fuzzy_enabled=field_enabled and key_enabled,
        ))
    return rules


def _resolve_min_length(
    field: EnumFieldMapping, defaults: EnumFuzzyDefaults,
) -> int:
    if field.fuzzy and field.fuzzy.min_length is not None:
        return field.fuzzy.min_length
    return defaults.min_length


class EnumFuzzyMatcher:
    """Resolve a raw string to a canonical enum value, exact first then fuzzy."""

    __slots__ = ("_rules", "_exact", "_gate_min_length")

    def __init__(self, field: EnumFieldMapping, defaults: EnumFuzzyDefaults) -> None:
        self._rules: list[_ResolvedRule] = _resolve_rules(field, defaults)
        self._exact: dict[str, _ResolvedRule] = {
            rule.source_normalized: rule for rule in self._rules
        }
        self._gate_min_length: int = _resolve_min_length(field, defaults)

    def match(self, raw: str) -> MatchResult | None:
        candidate = _MATCHER.normalize(raw)
        if not candidate:
            return None
        hit = self._exact.get(candidate)
        if hit is not None:
            result = MatchResult(
                canonical=hit.canonical,
                source_key=hit.source_original,
                mode="exact",
                distance=0,
            )
            _log.trace("enum exact match", input=raw, canonical=result.canonical)
            return result
        if len(candidate) < self._gate_min_length:
            _log.trace("enum match failed", input=raw)
            return None
        best = self._best_fuzzy(candidate)
        if best is None:
            _log.trace("enum match failed", input=raw)
            return None
        distance, rule = best
        result = MatchResult(
            canonical=rule.canonical,
            source_key=rule.source_original,
            mode="fuzzy",
            distance=distance,
        )
        _log.trace("enum fuzzy match", input=raw, canonical=result.canonical, distance=distance)
        return result

    def _best_fuzzy(self, candidate: str) -> tuple[int, _ResolvedRule] | None:
        """Walk enabled rules; return (distance, rule) with the minimum distance.

        Ties resolve to the first-declared rule via the stable iteration
        order of self._rules.
        """

        best: tuple[int, _ResolvedRule] | None = None
        for rule in self._rules:
            if not rule.fuzzy_enabled:
                continue
            distance = bounded_distance(
                candidate, rule.source_normalized, max_distance=rule.max_l_dist,
            )
            if distance > rule.max_l_dist:
                continue
            if best is None or distance < best[0]:
                best = (distance, rule)
        return best
