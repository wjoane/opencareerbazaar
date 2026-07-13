"""Pure matching logic for jobfitengine.

This package holds the ORM-free, app-free core of the matching feature:
the scoring contracts, the deterministic overall-score computation, and the
profile redaction applied before any prompt leaves for an LLM provider.
Clients (completion, registry) are injected by the app layer; this package
never touches SQLAlchemy or ``apps/api`` directly.
"""

from __future__ import annotations

from .contracts import (
    DIMENSIONS,
    RATIONALE_MAX_LENGTH,
    LlmMatchAssessment,
    MatchSubscores,
    MatchWeights,
)
from .llm_scorer import (
    DEFAULT_DIMENSIONS_SPEC,
    PROMPT_KEY,
    LlmMatchScore,
    LlmMatchScorer,
    MatchScoringParseError,
)
from .redaction import redact_profile
from .scoring import NoScorableDimensionsError, compute_overall

__all__ = [
    "DEFAULT_DIMENSIONS_SPEC",
    "DIMENSIONS",
    "PROMPT_KEY",
    "RATIONALE_MAX_LENGTH",
    "LlmMatchAssessment",
    "LlmMatchScore",
    "LlmMatchScorer",
    "MatchScoringParseError",
    "MatchSubscores",
    "MatchWeights",
    "NoScorableDimensionsError",
    "compute_overall",
    "redact_profile",
]
