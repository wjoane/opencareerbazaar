from __future__ import annotations

from decimal import Decimal

import pytest

from opencareerbazaar_matching import (
    MatchSubscores,
    MatchWeights,
    NoScorableDimensionsError,
    compute_overall,
)

_DEFAULT_WEIGHTS = MatchWeights(
    skills=0.30,
    experience=0.20,
    languages=0.15,
    location_remote=0.15,
    education=0.10,
    salary_fit=0.10,
)


def test_drops_null_dimensions_and_renormalizes() -> None:
    subscores = MatchSubscores(skills=1.0, languages=0.5)

    result = compute_overall(subscores, _DEFAULT_WEIGHTS)

    # (0.30*1.0 + 0.15*0.5) / (0.30 + 0.15) = 0.375 / 0.45 = 0.8333...
    assert result == Decimal("0.833")


def test_unrelated_job_ranks_below_related_job() -> None:
    """Perfect secondary dimensions must not lift a job in another occupation."""
    unrelated = MatchSubscores(
        skills=0.2, experience=0.2, languages=1.0, location_remote=1.0
    )
    related = MatchSubscores(
        skills=0.8, experience=0.8, languages=0.5, location_remote=0.5
    )

    unrelated_score = compute_overall(unrelated, _DEFAULT_WEIGHTS)

    assert unrelated_score == Decimal("0.500")
    assert unrelated_score < compute_overall(related, _DEFAULT_WEIGHTS)


def test_full_set_of_equal_scores_returns_that_score() -> None:
    subscores = MatchSubscores(
        skills=0.4,
        experience=0.4,
        languages=0.4,
        location_remote=0.4,
        education=0.4,
        salary_fit=0.4,
    )

    assert compute_overall(subscores, _DEFAULT_WEIGHTS) == Decimal("0.400")


def test_quantizes_to_three_places_half_up() -> None:
    # Single applicable dimension: overall == the subscore, rounded to 3dp.
    weights = MatchWeights(
        skills=1.0,
        experience=0,
        languages=0,
        location_remote=0,
        education=0,
        salary_fit=0,
    )

    assert compute_overall(MatchSubscores(skills=0.6665), weights) == Decimal("0.667")
    assert compute_overall(MatchSubscores(skills=0.6664), weights) == Decimal("0.666")


def test_zero_weight_dimension_excluded_from_renormalization() -> None:
    # languages is present but its weight is zero, so it must not pull the
    # average toward 0.5; the result is skills alone.
    weights = MatchWeights(
        skills=0.30,
        experience=0,
        languages=0,
        location_remote=0,
        education=0,
        salary_fit=0,
    )

    result = compute_overall(MatchSubscores(skills=1.0, languages=0.5), weights)

    assert result == Decimal("1.000")


def test_all_null_raises() -> None:
    with pytest.raises(NoScorableDimensionsError):
        compute_overall(MatchSubscores(), _DEFAULT_WEIGHTS)


def test_all_applicable_weights_zero_raises() -> None:
    # Present dimensions all have zero weight; the only positive weight
    # (satisfying MatchWeights' validator) applies to a null dimension.
    weights = MatchWeights(
        skills=0,
        experience=0,
        languages=0,
        location_remote=0,
        education=0,
        salary_fit=1.0,
    )

    with pytest.raises(NoScorableDimensionsError):
        compute_overall(MatchSubscores(skills=0.9, experience=0.8), weights)
