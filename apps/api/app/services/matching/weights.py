"""Build the :class:`MatchWeights` used to collapse subscores into an overall.

The six dimension weights live in application settings (``matching_weight_*``).
Both the scoring worker (:mod:`app.workers.matching_tasks`) and the feedback
service (which recomputes the overall on clear) need the same weights, so the
mapping from settings to :class:`MatchWeights` is defined once here.
"""

from __future__ import annotations

from app.core.config import Settings, settings
from opencareerbazaar_matching import MatchWeights


def build_match_weights(config: Settings | None = None) -> MatchWeights:
    """Assemble the current per-dimension weights from application settings."""
    config = config or settings
    return MatchWeights(
        skills=config.matching_weight_skills,
        experience=config.matching_weight_experience,
        languages=config.matching_weight_languages,
        location_remote=config.matching_weight_location_remote,
        education=config.matching_weight_education,
        salary_fit=config.matching_weight_salary_fit,
    )


__all__ = ["build_match_weights"]
