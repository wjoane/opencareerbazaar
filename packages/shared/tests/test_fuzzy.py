from __future__ import annotations

import dataclasses

import pytest

from jobfitengine_shared.fuzzy import (
    DEFAULT_MAX_EDIT_DISTANCE,
    DEFAULT_MIN_LENGTH,
    DEFAULT_SIMILARITY_THRESHOLD,
    ENUM_FUZZY_CONFIG,
    TITLE_FUZZY_CONFIG,
    FuzzyConfig,
    FuzzyStringMatcher,
    bounded_distance,
    similarity_score,
)


def test_canonical_defaults() -> None:
    assert DEFAULT_SIMILARITY_THRESHOLD == 90
    assert DEFAULT_MAX_EDIT_DISTANCE == 1
    assert DEFAULT_MIN_LENGTH == 5


def test_default_config_values() -> None:
    cfg = FuzzyConfig()
    assert cfg.threshold == 90
    assert cfg.max_edit_distance is None
    assert cfg.min_length == 0
    assert cfg.case_sensitive is False
    assert cfg.fold_accents is True
    assert cfg.collapse_ws is True


def test_config_is_frozen() -> None:
    cfg = FuzzyConfig()
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.threshold = 50  # type: ignore[misc]


def test_title_preset() -> None:
    assert TITLE_FUZZY_CONFIG.threshold == 90
    assert TITLE_FUZZY_CONFIG.min_length == 0
    assert TITLE_FUZZY_CONFIG.max_edit_distance is None


def test_enum_preset() -> None:
    assert ENUM_FUZZY_CONFIG.max_edit_distance == 1
    assert ENUM_FUZZY_CONFIG.min_length == 5


@pytest.mark.parametrize("bad", [-1, 101])
def test_threshold_out_of_range_rejected(bad: int) -> None:
    with pytest.raises(ValueError):
        FuzzyConfig(threshold=bad)


def test_negative_distance_rejected() -> None:
    with pytest.raises(ValueError):
        FuzzyConfig(max_edit_distance=-1)


def test_negative_min_length_rejected() -> None:
    with pytest.raises(ValueError):
        FuzzyConfig(min_length=-1)


def test_similarity_score_exact_is_100() -> None:
    assert similarity_score("senior engineer", "senior engineer") == 100


def test_similarity_score_two_empties_is_100() -> None:
    assert similarity_score("", "") == 100


def test_similarity_score_close() -> None:
    assert similarity_score("senior software engineer", "senior software enginer") >= 95


def test_similarity_score_distinct() -> None:
    assert similarity_score("senior engineer", "junior designer") < 75


def test_bounded_distance_counts_edits() -> None:
    assert bounded_distance("full-time", "full-tyme") == 1


def test_bounded_distance_respects_cutoff() -> None:
    assert bounded_distance("fll-tymee", "full-time", max_distance=1) > 1


def test_bounded_distance_unbounded_when_none() -> None:
    assert bounded_distance("abc", "abd") == 1


def test_matcher_normalize_folds_accents_and_whitespace() -> None:
    m = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)
    assert m.normalize("  Señor   Engineer ") == "senor engineer"


def test_matcher_similarity_is_a_score() -> None:
    m = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)
    assert m.similarity("Senior Engineer", "senior engineer") == 100


def test_matcher_matches_is_a_decision() -> None:
    m = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)
    assert m.matches("Senior Engineer", "Senior Engineer") is True
    assert m.matches("Senior Software Engineer", "Senior Software Architect") is False


def test_matcher_matches_empty_is_false() -> None:
    m = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)
    assert m.matches("", "") is False
    assert m.matches("Senior Engineer", "") is False


def test_matcher_distance_mode_decision() -> None:
    m = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)
    assert m.matches("full-time", "full-tyme") is True
    assert m.matches("full-time", "fll-tymee") is False


def test_matcher_min_length_gate_blocks_short_fuzzy() -> None:
    m = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)  # min_length=5
    assert m.matches("part", "pari") is False


def test_matcher_accent_fold_lets_input_reach_ascii_key() -> None:
    m = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)
    assert m.matches("rémote", "remote") is True


def test_matcher_distance_helper_normalizes() -> None:
    m = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)
    assert m.distance("Full-Time", "full-tyme", max_distance=1) == 1


def test_matcher_exact_short_input_matches_despite_min_length_gate() -> None:
    """Exact normalized pairs must match even when below min_length."""
    m = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)  # min_length=5
    assert m.matches("PT", "PT") is True    # len 2, would fail the gate without exact check
    assert m.matches("PT", "px") is False   # non-identical short pair still blocked
