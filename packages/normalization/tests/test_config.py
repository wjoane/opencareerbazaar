"""FieldMappingConfig loads & validates per-portal mapping blocks."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from jobfitengine_normalization import config
from jobfitengine_normalization.config import (
    EnumFieldFuzzy,
    EnumFieldMapping,
    EnumKeyFuzzy,
    EnumKeyRule,
    FieldMappingConfig,
)


def test_load_skips_portals_without_normalization_block(tmp_path: Path) -> None:
    p = tmp_path / "portals.yml"
    p.write_text(
        "version: 1\n"
        "portals:\n"
        "  - id: lever-palantir\n"
        "    name: Lever - Palantir\n"
        "    enabled: true\n"
        "    base_url: https://x\n"
        "    default_driver: json_api\n"
        "    normalization:\n"
        "      fields:\n"
        "        title:\n"
        "          - {strategy: jsonpath, path: raw.title}\n"
        "      enum_mappings:\n"
        "        employment_type:\n"
        "          mappings:\n"
        "            full-time: full_time\n"
        "            FULL_TIME: full_time\n"
        "  - id: no-norm\n"
        "    name: No Norm\n"
        "    enabled: true\n"
        "    base_url: https://x\n"
        "    default_driver: json_api\n"
    )

    mappings = config.load_normalization_configs(str(p))

    assert "lever-palantir" in mappings
    assert "no-norm" not in mappings
    palantir = mappings["lever-palantir"]
    assert palantir.fields["title"][0].strategy == "jsonpath"
    assert palantir.fields["title"][0].path == "raw.title"
    assert palantir.enum_mappings["employment_type"].mappings["full-time"].canonical == "full_time"


def test_field_strategy_requires_known_strategy_name(tmp_path: Path) -> None:
    p = tmp_path / "portals.yml"
    p.write_text(
        "version: 1\n"
        "portals:\n"
        "  - id: x\n"
        "    name: X\n"
        "    enabled: true\n"
        "    base_url: https://x\n"
        "    default_driver: json_api\n"
        "    normalization:\n"
        "      fields:\n"
        "        title:\n"
        "          - {strategy: telepathy, path: raw.title}\n"
    )

    with pytest.raises(config.ConfigValidationError):
        config.load_normalization_configs(str(p))


def test_enum_field_fuzzy_defaults_are_none_meaning_inherit() -> None:
    f = EnumFieldFuzzy()
    assert f.max_l_dist is None
    assert f.min_length is None
    assert f.enabled is True


def test_enum_field_fuzzy_rejects_negative_max_l_dist() -> None:
    with pytest.raises(ValidationError, match="must be >= 0"):
        EnumFieldFuzzy(max_l_dist=-1)


def test_enum_field_fuzzy_rejects_negative_min_length() -> None:
    with pytest.raises(ValidationError, match="must be >= 0"):
        EnumFieldFuzzy(min_length=-1)


def test_enum_key_fuzzy_rejects_min_length_via_extra_forbid() -> None:
    with pytest.raises(ValidationError, match="(?i)extra"):
        EnumKeyFuzzy.model_validate({"max_l_dist": 1, "min_length": 5})


def test_enum_key_fuzzy_accepts_max_l_dist_and_enabled() -> None:
    k = EnumKeyFuzzy(max_l_dist=2, enabled=False)
    assert k.max_l_dist == 2
    assert k.enabled is False


def test_enum_key_rule_requires_canonical() -> None:
    with pytest.raises(ValidationError, match="canonical"):
        EnumKeyRule.model_validate({})


def test_enum_key_rule_accepts_fuzzy_override() -> None:
    r = EnumKeyRule(canonical="full_time", fuzzy=EnumKeyFuzzy(max_l_dist=3))
    assert r.canonical == "full_time"
    assert r.fuzzy is not None
    assert r.fuzzy.max_l_dist == 3


def test_enum_field_mapping_requires_mappings_key() -> None:
    with pytest.raises(ValidationError, match="mappings"):
        EnumFieldMapping.model_validate({"fuzzy": {"max_l_dist": 1}})


def test_enum_field_mapping_rejects_empty_mappings() -> None:
    with pytest.raises(ValidationError, match="at least one"):
        EnumFieldMapping.model_validate({"mappings": {}})


def test_enum_field_mapping_accepts_minimal_form() -> None:
    m = EnumFieldMapping.model_validate({
        "mappings": {"Full-time": {"canonical": "full_time"}},
    })
    assert m.fuzzy is None
    assert m.mappings["Full-time"].canonical == "full_time"


def test_enum_field_mapping_rejects_unknown_fuzzy_key() -> None:
    with pytest.raises(ValidationError, match="(?i)extra"):
        EnumFieldMapping.model_validate({
            "fuzzy": {"bogus": 1},
            "mappings": {"X": {"canonical": "y"}},
        })


def test_per_key_shorthand_normalizes_to_canonical_dict() -> None:
    """`Full-time: full_time` and `Full-time: {canonical: full_time}` are equivalent."""
    short = EnumFieldMapping.model_validate({
        "mappings": {"Full-time": "full_time"},
    })
    expanded = EnumFieldMapping.model_validate({
        "mappings": {"Full-time": {"canonical": "full_time"}},
    })
    assert short.mappings["Full-time"].canonical == "full_time"
    assert short.model_dump() == expanded.model_dump()


def test_per_key_shorthand_can_mix_with_expanded() -> None:
    m = EnumFieldMapping.model_validate({
        "mappings": {
            "Full-time": "full_time",                                      # shorthand
            "Internship": {"canonical": "internship",                      # expanded
                            "fuzzy": {"max_l_dist": 2}},
        },
    })
    assert m.mappings["Full-time"].canonical == "full_time"
    assert m.mappings["Full-time"].fuzzy is None
    assert m.mappings["Internship"].fuzzy is not None
    assert m.mappings["Internship"].fuzzy.max_l_dist == 2


def test_legacy_flat_shorthand_at_field_level_is_accepted() -> None:
    """Pre-M2.2 flat ``{src: canonical}`` form is transparently promoted to the new shape."""
    m = EnumFieldMapping.model_validate({
        "Full-time": "full_time",
        "Part-time": "part_time",
    })
    assert m.mappings["Full-time"].canonical == "full_time"
    assert m.mappings["Part-time"].canonical == "part_time"
    assert m.fuzzy is None


def test_field_mapping_config_top_level_accepts_flat_shorthand() -> None:
    """FieldMappingConfig.enum_mappings accepts the legacy flat dict form."""
    config = FieldMappingConfig.model_validate({
        "enum_mappings": {
            "employment_type": {"Full-time": "full_time"},
        },
    })
    assert config.enum_mappings["employment_type"].mappings["Full-time"].canonical == "full_time"
