from __future__ import annotations

import pytest
from pydantic import ValidationError

from opencareerbazaar_matching import (
    RATIONALE_MAX_LENGTH,
    LlmMatchAssessment,
    MatchSubscores,
    MatchWeights,
)


def test_subscore_above_one_rejected() -> None:
    with pytest.raises(ValidationError):
        MatchSubscores(skills=1.5)


def test_subscore_below_zero_rejected() -> None:
    with pytest.raises(ValidationError):
        MatchSubscores(experience=-0.1)


def test_subscores_default_to_none() -> None:
    subscores = MatchSubscores()

    assert subscores.skills is None
    assert subscores.salary_fit is None


def test_all_zero_weights_rejected() -> None:
    with pytest.raises(ValidationError):
        MatchWeights(
            skills=0,
            experience=0,
            languages=0,
            location_remote=0,
            education=0,
            salary_fit=0,
        )


def test_negative_weight_rejected() -> None:
    with pytest.raises(ValidationError):
        MatchWeights(
            skills=-0.1,
            experience=0.2,
            languages=0,
            location_remote=0,
            education=0,
            salary_fit=0,
        )


def test_single_positive_weight_accepted() -> None:
    weights = MatchWeights(
        skills=0.5,
        experience=0,
        languages=0,
        location_remote=0,
        education=0,
        salary_fit=0,
    )

    assert weights.skills == 0.5


def test_rationale_length_capped() -> None:
    with pytest.raises(ValidationError):
        LlmMatchAssessment(
            subscores=MatchSubscores(skills=0.5),
            rationale="x" * (RATIONALE_MAX_LENGTH + 1),
        )
