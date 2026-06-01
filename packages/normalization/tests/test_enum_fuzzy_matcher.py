from __future__ import annotations

import pytest

from jobfitengine_normalization.config import EnumFieldMapping
from jobfitengine_normalization.extractors.enum_fuzzy import (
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


def _mapping(**entries: str) -> EnumFieldMapping:
    return EnumFieldMapping.model_validate({"mappings": entries})


def test_exact_match_lowercase() -> None:
    matcher = EnumFuzzyMatcher(_mapping(**{"Full-time": "full_time"}), EnumFuzzyDefaults())
    result = matcher.match("full-time")
    assert result == MatchResult(
        canonical="full_time", source_key="Full-time", mode="exact", distance=0,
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


def _mapping_with_fuzzy(fuzzy: dict | None, **entries) -> EnumFieldMapping:
    """Build an EnumFieldMapping with a field-level fuzzy block and mixed-shape entries."""
    blob: dict = {"mappings": entries}
    if fuzzy is not None:
        blob["fuzzy"] = fuzzy
    return EnumFieldMapping.model_validate(blob)


def test_fuzzy_match_within_max_l_dist() -> None:
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 1, "min_length": 5}, **{"Full-time": "full_time"}),
        EnumFuzzyDefaults(),
    )
    result = matcher.match("Full-tyme")  # one substitution
    assert result is not None
    assert result.mode == "fuzzy"
    assert result.distance == 1
    assert result.canonical == "full_time"


def test_fuzzy_miss_beyond_max_l_dist() -> None:
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 1, "min_length": 5}, **{"Full-time": "full_time"}),
        EnumFuzzyDefaults(),
    )
    assert matcher.match("Fll-tymee") is None  # distance 2


def test_min_length_blocks_fuzzy_for_short_input() -> None:
    """Input shorter than min_length must NOT fuzz-match. Exact lookups are unaffected."""
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 1, "min_length": 5}, **{"part_time": "part_time"}),
        EnumFuzzyDefaults(),
    )
    assert matcher.match("part") is None       # len 4 < 5, fuzzy gate active
    assert matcher.match("part_time") is not None  # exact still works


def test_min_length_uses_global_default_when_field_omits_it() -> None:
    """defaults.min_length kicks in if field doesn't override."""
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 1}, **{"abcdefghi": "x"}),
        EnumFuzzyDefaults(max_l_dist=1, min_length=7),
    )
    assert matcher.match("abcdef") is None       # len 6 < 7, gated
    assert matcher.match("abcdefXhi") is not None  # len 9, distance 1, allowed


def test_field_default_max_l_dist_used_when_global_smaller() -> None:
    """Field-level fuzzy.max_l_dist beats the global default."""
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 3, "min_length": 4}, **{"Full-time": "full_time"}),
        EnumFuzzyDefaults(max_l_dist=1, min_length=5),
    )
    assert matcher.match("Fll-tymee") is not None  # distance 2, allowed by field's 3


def test_per_key_override_loosens_max_l_dist() -> None:
    field = EnumFieldMapping.model_validate({
        "fuzzy": {"max_l_dist": 1, "min_length": 4},
        "mappings": {
            "Full-time":  {"canonical": "full_time"},
            "Internship": {"canonical": "internship", "fuzzy": {"max_l_dist": 3}},
        },
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults())
    # 'Internshyp' (1) is allowed everywhere; 'Internshyyy' (3) needs the override.
    assert matcher.match("Internshyyy") is not None


def test_per_key_override_disables_fuzz_for_one_key() -> None:
    field = EnumFieldMapping.model_validate({
        "fuzzy": {"max_l_dist": 2, "min_length": 2},
        "mappings": {
            "Full-time": {"canonical": "full_time"},
            "PT":        {"canonical": "part_time", "fuzzy": {"enabled": False}},
        },
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults())
    assert matcher.match("PT") is not None            # exact still works
    assert matcher.match("PX") is None                # fuzz disabled for PT key
    assert matcher.match("Full-tyme") is not None     # other key still fuzz-matches


def test_field_disables_fuzz_for_all_keys() -> None:
    field = EnumFieldMapping.model_validate({
        "fuzzy": {"enabled": False},
        "mappings": {"Full-time": {"canonical": "full_time"}},
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults())
    assert matcher.match("Full-time") is not None    # exact survives
    assert matcher.match("Full-tyme") is None        # fuzz disabled


def test_tie_break_prefers_first_declared_rule() -> None:
    field = EnumFieldMapping.model_validate({
        "fuzzy": {"max_l_dist": 2, "min_length": 4},
        "mappings": {
            "abcde": {"canonical": "first"},
            "abxde": {"canonical": "second"},
        },
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults())
    result = matcher.match("abqde")  # distance 1 from both
    assert result is not None
    assert result.canonical == "first"


def test_lower_distance_wins_over_first_declared() -> None:
    """Tie-break only kicks in when distances are equal. Closer wins outright."""
    field = EnumFieldMapping.model_validate({
        "fuzzy": {"max_l_dist": 3, "min_length": 4},
        "mappings": {
            "alpha":  {"canonical": "first"},   # distance 2 from "alphaxy"
            "alphax": {"canonical": "second"},  # distance 1 from "alphaxy"
        },
    })
    matcher = EnumFuzzyMatcher(field, EnumFuzzyDefaults())
    result = matcher.match("alphaxy")
    assert result is not None
    assert result.canonical == "second"
    assert result.distance == 1


def test_max_l_dist_zero_is_exact_only() -> None:
    matcher = EnumFuzzyMatcher(
        _mapping_with_fuzzy({"max_l_dist": 0, "min_length": 4}, **{"Full-time": "full_time"}),
        EnumFuzzyDefaults(),
    )
    assert matcher.match("Full-time") is not None
    assert matcher.match("Full-tyme") is None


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


def test_defaults_unchanged_after_refactor() -> None:
    d = EnumFuzzyDefaults()
    assert d.max_l_dist == 1
    assert d.min_length == 5


def test_duplicate_source_keys_that_normalize_identically_raise() -> None:
    """Two source keys normalizing to the same string is a config error."""
    field = EnumFieldMapping.model_validate({
        "mappings": {
            "Resume": {"canonical": "resume"},
            "résumé": {"canonical": "resume"},
        }
    })
    with pytest.raises(ValueError, match="normalize"):
        EnumFuzzyMatcher(field, EnumFuzzyDefaults())


def test_duplicate_source_keys_with_different_canonicals_raise() -> None:
    """Ambiguous normalization collision — would silently drop a mapping."""
    field = EnumFieldMapping.model_validate({
        "mappings": {
            "Full Time": {"canonical": "full_time"},
            "full  time": {"canonical": "permanent"},  # extra space collapses to same key
        }
    })
    with pytest.raises(ValueError, match="normalize"):
        EnumFuzzyMatcher(field, EnumFuzzyDefaults())
