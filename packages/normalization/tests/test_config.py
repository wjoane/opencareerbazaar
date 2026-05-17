"""FieldMappingConfig loads & validates per-portal mapping blocks."""

from __future__ import annotations

from pathlib import Path

import pytest

from jobfitengine_normalization import config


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
        "          full-time: full_time\n"
        "          FULL_TIME: full_time\n"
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
    assert palantir.enum_mappings["employment_type"]["full-time"] == "full_time"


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
