"""Fuzzy enum matching engine.

Builds an immutable list of resolved per-key rules from a configured
EnumFieldMapping using a global EnumFuzzyDefaults, then answers
match queries with case-insensitive exact lookup followed by a
length-gated fuzzy pass via rapidfuzz Levenshtein distance. Fuzziness
is global; there is no per-field or per-key tuning.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from opencareerbazaar_shared.fuzzy import (
    DEFAULT_MAX_EDIT_DISTANCE,
    DEFAULT_MIN_LENGTH,
    FuzzyStringMatcher,
    bounded_distance,
)

from opencareerbazaar_shared.logging import get_logger

from ..config import EnumFieldMapping

_log = get_logger("normalization")

_MATCHER = FuzzyStringMatcher()


@dataclass(frozen=True, slots=True)
class EnumFuzzyDefaults:
    """Global defaults for fuzzy enum matching. Pipeline-wide.

    The normalization package is env-free; the API layer
    (apps/api/app/core/config.py) reads FUZZY_ENUM_MAX_DIST and
    FUZZY_MIN_LENGTH and constructs this value object when building the
    pipeline.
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


@dataclass(frozen=True, slots=True)
class MatchResult:
    canonical: str
    source_key: str
    mode: Literal["exact", "fuzzy"]
    distance: int


def _resolve_rules(field: EnumFieldMapping) -> list[_ResolvedRule]:
    """Normalize each source key into one rule; reject collisions.

    Raises ``ValueError`` when two source keys normalize to the same string —
    a configuration error that would otherwise silently drop one mapping.
    """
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
        rules.append(
            _ResolvedRule(
                source_normalized=normalized,
                source_original=source,
                canonical=rule.canonical,
            )
        )
    return rules


class EnumFuzzyMatcher:
    """Resolve a raw string to a canonical enum value, exact first then fuzzy.

    Fuzziness is global: every rule shares ``defaults.max_l_dist`` and the
    ``defaults.min_length`` gate. There is no per-field or per-key tuning.
    """

    __slots__ = ("_rules", "_exact", "_max_l_dist", "_gate_min_length")

    def __init__(self, field: EnumFieldMapping, defaults: EnumFuzzyDefaults) -> None:
        self._rules: list[_ResolvedRule] = _resolve_rules(field)
        self._exact: dict[str, _ResolvedRule] = {
            rule.source_normalized: rule for rule in self._rules
        }
        self._max_l_dist: int = defaults.max_l_dist
        self._gate_min_length: int = defaults.min_length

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
        """Walk rules; return (distance, rule) with the minimum distance.

        Ties resolve to the first-declared rule via the stable iteration
        order of self._rules.
        """

        best: tuple[int, _ResolvedRule] | None = None
        for rule in self._rules:
            distance = bounded_distance(
                candidate,
                rule.source_normalized,
                max_distance=self._max_l_dist,
            )
            if distance > self._max_l_dist:
                continue
            if best is None or distance < best[0]:
                best = (distance, rule)
        return best
