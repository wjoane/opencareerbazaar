"""FieldMappingConfig loads & validates per-portal mapping blocks."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from opencareerbazaar_normalization import config
from opencareerbazaar_normalization.config import (
    EnumFieldMapping,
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
        "        employment_type:\n"
        "          - strategy: enum_mapping\n"
        "            path: raw.commitment\n"
        "            mapping:\n"
        "              full-time: full_time\n"
        "              FULL_TIME: full_time\n"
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


def test_enum_key_rule_requires_canonical() -> None:
    with pytest.raises(ValidationError, match="canonical"):
        EnumKeyRule.model_validate({})


def test_enum_field_mapping_requires_mappings_key() -> None:
    with pytest.raises(ValidationError, match="mappings"):
        EnumFieldMapping.model_validate({})  # empty -> "mappings must declare at least one entry"


def test_enum_field_mapping_rejects_empty_mappings() -> None:
    with pytest.raises(ValidationError, match="at least one"):
        EnumFieldMapping.model_validate({"mappings": {}})


def test_enum_field_mapping_accepts_minimal_form() -> None:
    m = EnumFieldMapping.model_validate(
        {
            "mappings": {"Full-time": {"canonical": "full_time"}},
        }
    )
    assert m.mappings["Full-time"].canonical == "full_time"


def test_field_level_fuzzy_block_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EnumFieldMapping.model_validate(
            {
                "fuzzy": {"max_l_dist": 2},
                "mappings": {"TELECOMMUTE": "remote"},
            }
        )


def test_per_key_fuzzy_override_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EnumFieldMapping.model_validate(
            {
                "mappings": {"Hybrid": {"canonical": "hybrid", "fuzzy": {"max_l_dist": 1}}},
            }
        )


def test_plain_mapping_still_loads() -> None:
    m = EnumFieldMapping.model_validate({"mappings": {"TELECOMMUTE": "remote"}})
    assert m.mappings["TELECOMMUTE"].canonical == "remote"


def test_per_key_shorthand_normalizes_to_canonical_dict() -> None:
    """`Full-time: full_time` and `Full-time: {canonical: full_time}` are equivalent."""
    short = EnumFieldMapping.model_validate(
        {
            "mappings": {"Full-time": "full_time"},
        }
    )
    expanded = EnumFieldMapping.model_validate(
        {
            "mappings": {"Full-time": {"canonical": "full_time"}},
        }
    )
    assert short.mappings["Full-time"].canonical == "full_time"
    assert short.model_dump() == expanded.model_dump()


def test_per_key_shorthand_can_mix_with_expanded() -> None:
    m = EnumFieldMapping.model_validate(
        {
            "mappings": {
                "Full-time": "full_time",  # shorthand
                "Internship": {"canonical": "internship"},  # expanded
            },
        }
    )
    assert m.mappings["Full-time"].canonical == "full_time"
    assert m.mappings["Internship"].canonical == "internship"


def test_legacy_flat_shorthand_at_field_level_is_accepted() -> None:
    """Pre-M2.2 flat ``{src: canonical}`` form is transparently promoted to the new shape."""
    m = EnumFieldMapping.model_validate(
        {
            "Full-time": "full_time",
            "Part-time": "part_time",
        }
    )
    assert m.mappings["Full-time"].canonical == "full_time"
    assert m.mappings["Part-time"].canonical == "part_time"


def test_field_mapping_config_rejects_top_level_enum_mappings() -> None:
    """The standalone ``enum_mappings`` block is no longer a valid input shape;
    tables are declared inline via ``mapping:`` on the strategy."""
    with pytest.raises(ValidationError, match="no longer supported"):
        FieldMappingConfig.model_validate(
            {
                "enum_mappings": {
                    "employment_type": {"Full-time": "full_time"},
                },
            }
        )


def test_inline_mapping_is_promoted_into_enum_mappings() -> None:
    """An inline ``mapping:`` on an enum_mapping strategy becomes an enum_mappings entry."""
    cfg = FieldMappingConfig.model_validate(
        {
            "fields": {
                "employment_type": [
                    {
                        "strategy": "enum_mapping",
                        "path": "raw.employment_type",
                        "mapping": {"FULL_TIME": "full_time", "Permanent": "full_time"},
                    },
                ],
            },
        }
    )
    field = cfg.enum_mappings["employment_type"]
    assert field.mappings["FULL_TIME"].canonical == "full_time"
    assert field.mappings["Permanent"].canonical == "full_time"


def test_inline_mapping_is_stripped_from_the_strategy_spec() -> None:
    """The promoted ``mapping:`` key is removed; the strategy keeps strategy + path."""
    cfg = FieldMappingConfig.model_validate(
        {
            "fields": {
                "employment_type": [
                    {
                        "strategy": "enum_mapping",
                        "path": "raw.employment_type",
                        "mapping": {"FULL_TIME": "full_time"},
                    },
                ],
            },
        }
    )
    spec = cfg.fields["employment_type"][0]
    assert spec.strategy == "enum_mapping"
    assert spec.path == "raw.employment_type"
    assert not hasattr(spec, "mapping")


def test_inline_mapping_coexists_with_a_fallback_strategy() -> None:
    """Inline mapping does not disturb other strategies in the same field's chain."""
    cfg = FieldMappingConfig.model_validate(
        {
            "fields": {
                "employment_type": [
                    {
                        "strategy": "enum_mapping",
                        "path": "raw.employment_type",
                        "mapping": {"FULL_TIME": "full_time"},
                    },
                    {"strategy": "literal", "value": "full_time"},
                ],
            },
        }
    )
    assert [s.strategy for s in cfg.fields["employment_type"]] == ["enum_mapping", "literal"]
    assert cfg.enum_mappings["employment_type"].mappings["FULL_TIME"].canonical == "full_time"


def test_inline_mapping_on_non_enum_strategy_is_rejected() -> None:
    """``mapping`` is only allowed on the ``enum_mapping`` strategy; placing it on
    a ``regex`` strategy must fail at load time. Chain a separate
    ``enum_mapping`` strategy to canonicalize a regex-extracted value."""
    with pytest.raises(ValidationError, match="only allowed on the 'enum_mapping' strategy"):
        FieldMappingConfig.model_validate(
            {
                "fields": {
                    "employment_type": [
                        {
                            "strategy": "regex",
                            "path": "raw.body_text",
                            "pattern": r"Type:\s*(Temps plein|Temps partiel)",
                            "mapping": {"Temps plein": "full_time", "Temps partiel": "part_time"},
                        },
                    ],
                },
            }
        )


def test_inline_mapping_with_fuzzy_block_is_rejected() -> None:
    """The inline table is validated as an EnumFieldMapping, so a ``fuzzy:``
    block inside it is no longer accepted — fuzziness is global-only."""
    with pytest.raises(ValidationError):
        FieldMappingConfig.model_validate(
            {
                "fields": {
                    "employment_type": [
                        {
                            "strategy": "enum_mapping",
                            "path": "raw.employment_type",
                            "mapping": {
                                "fuzzy": {"max_l_dist": 2, "min_length": 4},
                                "mappings": {"Full-time": "full_time"},
                            },
                        },
                    ],
                },
            }
        )


def test_enum_mapping_strategy_without_inline_mapping_is_rejected() -> None:
    """With the block form gone, an ``enum_mapping`` strategy has no table source
    unless it carries an inline ``mapping:`` — fail fast at load time."""
    with pytest.raises(ValidationError, match="no inline 'mapping:' table"):
        FieldMappingConfig.model_validate(
            {
                "fields": {
                    "employment_type": [
                        {"strategy": "enum_mapping", "path": "raw.employment_type"},
                    ],
                },
            }
        )


def test_two_inline_mappings_on_same_field_are_rejected() -> None:
    with pytest.raises(ValidationError, match="more than one inline 'mapping'"):
        FieldMappingConfig.model_validate(
            {
                "fields": {
                    "employment_type": [
                        {
                            "strategy": "enum_mapping",
                            "path": "raw.a",
                            "mapping": {"FULL_TIME": "full_time"},
                        },
                        {
                            "strategy": "enum_mapping",
                            "path": "raw.b",
                            "mapping": {"PART_TIME": "part_time"},
                        },
                    ],
                },
            }
        )


def test_inline_mapping_loads_from_yaml(tmp_path: Path) -> None:
    p = tmp_path / "portals.yml"
    p.write_text(
        "version: 1\n"
        "portals:\n"
        "  - id: lever-x\n"
        "    name: Lever X\n"
        "    enabled: true\n"
        "    base_url: https://x\n"
        "    default_driver: json_api\n"
        "    normalization:\n"
        "      fields:\n"
        "        employment_type:\n"
        "          - strategy: enum_mapping\n"
        "            path: raw.employment_type\n"
        "            mapping:\n"
        "              FULL_TIME: full_time\n"
        "              Permanent: full_time\n"
    )

    mappings = config.load_normalization_configs(str(p))

    cfg = mappings["lever-x"]
    assert cfg.fields["employment_type"][0].strategy == "enum_mapping"
    assert cfg.enum_mappings["employment_type"].mappings["Permanent"].canonical == "full_time"


def test_top_level_enum_mappings_in_yaml_surfaces_as_config_validation_error(
    tmp_path: Path,
) -> None:
    p = tmp_path / "portals.yml"
    p.write_text(
        "version: 1\n"
        "portals:\n"
        "  - id: lever-x\n"
        "    name: Lever X\n"
        "    enabled: true\n"
        "    base_url: https://x\n"
        "    default_driver: json_api\n"
        "    normalization:\n"
        "      fields:\n"
        "        title:\n"
        "          - strategy: jsonpath\n"
        "            path: raw.title\n"
        "      enum_mappings:\n"
        "        employment_type:\n"
        "          mappings:\n"
        "            Full-time: full_time\n"
    )

    with pytest.raises(config.ConfigValidationError):
        config.load_normalization_configs(str(p))
