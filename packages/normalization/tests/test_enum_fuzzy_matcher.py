from __future__ import annotations

import pytest

from opencareerbazaar_normalization.config import EnumFieldMapping
from opencareerbazaar_normalization.extractors.enum_fuzzy import (
    EnumFuzzyDefaults,
    EnumFuzzyMatcher,
    MatchResult,
)


def test_defaults_are_one_and_five() -> None:
    defaults = EnumFuzzyDefaults()
    assert defaults.max_l_dist == 1
    assert defaults.min_length == 5


def test_defaults_are_frozen() -> None:
    import dataclasses

    defaults = EnumFuzzyDefaults()
    try:
        defaults.max_l_dist = 2  # type: ignore[misc]
    except dataclasses.FrozenInstanceError:
        return
    raise AssertionError("EnumFuzzyDefaults should be frozen")


def test_negative_defaults_rejected() -> None:
    with pytest.raises(ValueError):
        EnumFuzzyDefaults(max_l_dist=-1)
    with pytest.raises(ValueError):
        EnumFuzzyDefaults(min_length=-1)


def _mapping(**entries: str) -> EnumFieldMapping:
    return EnumFieldMapping.model_validate({"mappings": entries})


def test_exact_match_lowercase() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    result = matcher.match("full-time")
    assert result == MatchResult(
        canonical="full_time",
        source_key="Full-time",
        mode="exact",
        distance=0,
    )


def test_exact_match_preserves_original_key_in_provenance() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"TELECOMMUTE": "remote"}), EnumFuzzyDefaults())
    result = matcher.match("telecommute")
    assert result is not None
    assert result.source_key == "TELECOMMUTE"


def test_exact_match_ignores_surrounding_whitespace() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    result = matcher.match("  Full-time  ")
    assert result is not None
    assert result.canonical == "full_time"


def test_empty_input_returns_none() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    assert matcher.match("") is None
    assert matcher.match("   ") is None


def test_no_match_returns_none() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    assert matcher.match("permanent") is None


def test_exact_match_works_for_short_keys_below_min_length() -> None:
    """min_length gates fuzzy, NOT exact. 'PT' (len 2) still matches exactly."""
    matcher = EnumFuzzyMatcher(_mapping(PT="part_time"), EnumFuzzyDefaults())
    result = matcher.match("PT")
    assert result is not None
    assert result.mode == "exact"


def test_fuzzy_match_within_global_max_l_dist() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    result = matcher.match("Full-tyme")  # one substitution, len 9 >= 5
    assert result is not None
    assert result.mode == "fuzzy"
    assert result.distance == 1
    assert result.canonical == "full_time"


def test_fuzzy_miss_beyond_global_max_l_dist() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    assert matcher.match("Fll-tymee") is None  # distance 2 > default 1


def test_min_length_blocks_fuzzy_for_short_input() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"part_time": "part_time"}), EnumFuzzyDefaults())
    assert matcher.match("part") is None  # len 4 < 5, gated
    assert matcher.match("part_time") is not None  # exact still works


def test_min_length_uses_global_default() -> None:
    matcher = EnumFuzzyMatcher(
        _mapping(**{"abcdefghi": "x"}),
        EnumFuzzyDefaults(max_l_dist=1, min_length=7),
    )
    assert matcher.match("abcdef") is None  # len 6 < 7, gated
    assert matcher.match("abcdefXhi") is not None  # len 9, distance 1, allowed


def test_global_max_l_dist_zero_is_exact_only() -> None:
    matcher = EnumFuzzyMatcher(
        _mapping(**{"Full-time": "full_time"}),
        EnumFuzzyDefaults(max_l_dist=0, min_length=4),
    )
    assert matcher.match("Full-time") is not None
    assert matcher.match("Full-tyme") is None


def test_tie_break_prefers_first_declared_rule() -> None:
    field = EnumFieldMapping.model_validate(
        {
            "mappings": {
                "abcde": {"canonical": "first"},
                "abxde": {"canonical": "second"},
            },
        }
    )
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults(max_l_dist=2, min_length=4))
    result = matcher.match("abqde")  # distance 1 from both
    assert result is not None
    assert result.canonical == "first"


def test_lower_distance_wins_over_first_declared() -> None:
    field = EnumFieldMapping.model_validate(
        {
            "mappings": {
                "alpha": {"canonical": "first"},  # distance 2 from "alphaxy"
                "alphax": {"canonical": "second"},  # distance 1 from "alphaxy"
            },
        }
    )
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults(max_l_dist=3, min_length=4))
    result = matcher.match("alphaxy")
    assert result is not None
    assert result.canonical == "second"
    assert result.distance == 1


def test_accented_input_matches_ascii_key_exactly() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"remote": "remote"}), EnumFuzzyDefaults())
    result = matcher.match("rémote")  # folds to "remote" -> exact
    assert result is not None
    assert result.mode == "exact"
    assert result.canonical == "remote"


def test_internal_whitespace_collapsed_before_match() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"full time": "full_time"}), EnumFuzzyDefaults())
    result = matcher.match("full   time")  # collapses to "full time" -> exact
    assert result is not None
    assert result.canonical == "full_time"


def test_duplicate_source_keys_that_normalize_identically_raise() -> None:
    field = EnumFieldMapping.model_validate(
        {
            "mappings": {
                "Resume": {"canonical": "resume"},
                "résumé": {"canonical": "resume"},
            }
        }
    )
    with pytest.raises(ValueError, match="normalize"):
        EnumFuzzyMatcher(field, EnumFuzzyDefaults())


def test_duplicate_source_keys_with_different_canonicals_raise() -> None:
    field = EnumFieldMapping.model_validate(
        {
            "mappings": {
                "Full Time": {"canonical": "full_time"},
                "full  time": {"canonical": "permanent"},
            }
        }
    )
    with pytest.raises(ValueError, match="normalize"):
        EnumFuzzyMatcher(field, EnumFuzzyDefaults())
