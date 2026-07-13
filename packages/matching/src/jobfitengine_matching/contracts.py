"""Pydantic contracts for LLM match scoring.

The six fit dimensions are the single source of truth for both the subscores
returned by the LLM judge and the weights used to collapse them into one
overall score. ``DIMENSIONS`` fixes their canonical order so scoring stays
deterministic.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

DIMENSIONS: tuple[str, ...] = (
    "skills",
    "experience",
    "languages",
    "location_remote",
    "education",
    "salary_fit",
)

RATIONALE_MAX_LENGTH = 2000
"""Upper bound on the LLM rationale length. A short, evidence-grounded
explanation never needs more; the cap keeps a runaway generation from being
persisted verbatim."""


class MatchSubscores(BaseModel):
    """Per-dimension fit scores in ``[0, 1]``.

    Any dimension the job posting does not state is ``None`` and is dropped
    from the overall computation (never treated as a zero).
    """

    skills: float | None = Field(default=None, ge=0, le=1)
    experience: float | None = Field(default=None, ge=0, le=1)
    languages: float | None = Field(default=None, ge=0, le=1)
    location_remote: float | None = Field(default=None, ge=0, le=1)
    education: float | None = Field(default=None, ge=0, le=1)
    salary_fit: float | None = Field(default=None, ge=0, le=1)


class LlmMatchAssessment(BaseModel):
    """Validated LLM judge output: per-dimension subscores plus a rationale."""

    subscores: MatchSubscores
    rationale: str = Field(max_length=RATIONALE_MAX_LENGTH)


class MatchWeights(BaseModel):
    """Non-negative weights for the overall-score weighted average.

    At least one weight must be positive, otherwise no score could ever be
    produced.
    """

    skills: float = Field(ge=0)
    experience: float = Field(ge=0)
    languages: float = Field(ge=0)
    location_remote: float = Field(ge=0)
    education: float = Field(ge=0)
    salary_fit: float = Field(ge=0)

    @model_validator(mode="after")
    def _require_one_positive_weight(self) -> MatchWeights:
        if not any(getattr(self, dimension) > 0 for dimension in DIMENSIONS):
            raise ValueError("at least one weight must be positive")
        return self


__all__ = [
    "DIMENSIONS",
    "RATIONALE_MAX_LENGTH",
    "LlmMatchAssessment",
    "MatchSubscores",
    "MatchWeights",
]
