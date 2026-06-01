"""Fuzzy string matching built on rapidfuzz Levenshtein.

Single matching surface for the codebase. ``FuzzyStringMatcher.similarity``
returns a 0-100 score; ``FuzzyStringMatcher.matches`` returns a boolean
decision (threshold applied internally). Presets pin the
component-specific configurations (title dedup, enum normalization).

Importing this module pulls in rapidfuzz; import ``jobfitengine_shared.text``
instead when only normalization is needed.
"""

from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz.distance import Levenshtein

from . import text

DEFAULT_SIMILARITY_THRESHOLD = 90   # 0-100 normalized-similarity cutoff
DEFAULT_MAX_EDIT_DISTANCE = 1
DEFAULT_MIN_LENGTH = 5


@dataclass(frozen=True, slots=True)
class FuzzyConfig:
    """Configuration for one matcher.

    ``max_edit_distance`` selects the mode: when set, ``matches`` uses a
    bounded Levenshtein distance; when ``None`` it uses the similarity
    ``threshold``. ``min_length`` gates the fuzzy decision: inputs
    shorter than it never fuzzy-match.
    """

    threshold: int = DEFAULT_SIMILARITY_THRESHOLD
    max_edit_distance: int | None = None
    min_length: int = 0
    case_sensitive: bool = False
    fold_accents: bool = True
    collapse_ws: bool = True

    def __post_init__(self) -> None:
        if not 0 <= self.threshold <= 100:
            raise ValueError(f"threshold must be in 0..100, got {self.threshold}")
        if self.max_edit_distance is not None and self.max_edit_distance < 0:
            raise ValueError(
                f"max_edit_distance must be >= 0, got {self.max_edit_distance}"
            )
        if self.min_length < 0:
            raise ValueError(f"min_length must be >= 0, got {self.min_length}")


DEFAULT_FUZZY_CONFIG = FuzzyConfig()
TITLE_FUZZY_CONFIG = FuzzyConfig(
    threshold=DEFAULT_SIMILARITY_THRESHOLD, min_length=0,
)
ENUM_FUZZY_CONFIG = FuzzyConfig(
    max_edit_distance=DEFAULT_MAX_EDIT_DISTANCE, min_length=DEFAULT_MIN_LENGTH,
)


def similarity_score(left: str, right: str) -> int:
    """Normalized Levenshtein similarity as a 0-100 int. Assumes normalized input."""

    return int(round(100 * Levenshtein.normalized_similarity(left, right)))


def bounded_distance(left: str, right: str, *, max_distance: int | None = None) -> int:
    """Levenshtein edit distance. Assumes normalized input.

    When ``max_distance`` is set, rapidfuzz short-circuits via
    ``score_cutoff = max_distance + 1``: distances beyond the cutoff are
    reported as the cutoff, so callers must compare ``<= max_distance``.
    """

    if max_distance is None:
        return Levenshtein.distance(left, right)
    return Levenshtein.distance(left, right, score_cutoff=max_distance + 1)


class FuzzyStringMatcher:
    """Configured fuzzy matcher: normalize, then score, or decide.

    ``similarity`` returns a 0-100 score. ``matches`` returns a boolean
    decision: empty input never matches; inputs shorter than
    ``config.min_length`` never fuzzy-match; distance mode is used when
    ``config.max_edit_distance`` is set, otherwise the similarity
    ``threshold`` applies.
    """

    __slots__ = ("_config",)

    def __init__(self, config: FuzzyConfig = DEFAULT_FUZZY_CONFIG) -> None:
        self._config = config

    @property
    def config(self) -> FuzzyConfig:
        return self._config

    def normalize(self, value: str) -> str:
        return text.normalize_for_match(
            value,
            case_sensitive=self._config.case_sensitive,
            fold_accents=self._config.fold_accents,
            collapse_ws=self._config.collapse_ws,
        )

    def similarity(self, left: str, right: str) -> int:
        return similarity_score(self.normalize(left), self.normalize(right))

    def distance(self, left: str, right: str, *, max_distance: int | None = None) -> int:
        bound = self._config.max_edit_distance if max_distance is None else max_distance
        return bounded_distance(self.normalize(left), self.normalize(right), max_distance=bound)

    def matches(self, left: str, right: str) -> bool:
        norm_left = self.normalize(left)
        norm_right = self.normalize(right)
        if not norm_left or not norm_right:
            return False
        if norm_left == norm_right:
            return True
        gate = self._config.min_length
        if gate and (len(norm_left) < gate or len(norm_right) < gate):
            return False
        max_dist = self._config.max_edit_distance
        if max_dist is not None:
            return bounded_distance(norm_left, norm_right, max_distance=max_dist) <= max_dist
        return similarity_score(norm_left, norm_right) >= self._config.threshold
