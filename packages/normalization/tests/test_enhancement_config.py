from __future__ import annotations

import textwrap

import pytest

from jobfitengine_normalization.config import (
    ConfigValidationError,
    EnhancementConfig,
    load_enhancement_configs,
)


def test_enhancement_config_parses_field_list():
    cfg = EnhancementConfig.model_validate(
        {"prompt_key": "enhancement/default", "fields": ["seniority", "remote_policy"]}
    )
    assert cfg.prompt_key == "enhancement/default"
    assert cfg.fields == ["seniority", "remote_policy"]
    assert cfg.timeout_seconds is None


def test_enhancement_config_rejects_unknown_field():
    with pytest.raises(ValueError):
        EnhancementConfig.model_validate(
            {"prompt_key": "enhancement/default", "fields": ["not_a_field"]}
        )


def test_enhancement_config_rejects_empty_fields():
    with pytest.raises(ValueError):
        EnhancementConfig.model_validate(
            {"prompt_key": "enhancement/default", "fields": []}
        )


def test_enhancement_config_rejects_unknown_scaffold():
    # A typo'd scaffold must fail at config-load (a permanent, attributable
    # error) rather than detonating at runtime inside the composer.
    with pytest.raises(ValueError, match="scaffold"):
        EnhancementConfig.model_validate(
            {"prompt_key": "enhancement/does-not-exist", "fields": ["seniority"]}
        )


def test_enhancement_config_rejects_coercible_field_without_prompt():
    # `skills` is coercible (in ENHANCEMENT_FIELD_COERCERS) but has no
    # `normalization/skills` prompt for the composer, so it must be rejected
    # at config-load time rather than blowing up at runtime.
    with pytest.raises(ValueError, match="no 'normalization/<field>' prompt"):
        EnhancementConfig.model_validate(
            {"prompt_key": "enhancement/default", "fields": ["skills"]}
        )


def test_load_enhancement_configs_reads_block(tmp_path):
    doc = textwrap.dedent(
        """
        portals:
          - id: portal-a
            enhancement:
              prompt_key: enhancement/default
              fields: [seniority, remote_policy]
          - id: portal-b
            normalization:
              fields:
                title: [{strategy: jsonpath, path: raw.title}]
        """
    )
    p = tmp_path / "portals.yml"
    p.write_text(doc, encoding="utf-8")

    configs = load_enhancement_configs(p)
    assert set(configs) == {"portal-a"}  # portal-b has no enhancement block
    assert configs["portal-a"].fields == ["seniority", "remote_policy"]


def test_load_enhancement_configs_missing_portals_key(tmp_path):
    p = tmp_path / "bad.yml"
    p.write_text("not_portals: 1", encoding="utf-8")
    with pytest.raises(ConfigValidationError):
        load_enhancement_configs(p)


def test_example_config_has_enhancement_and_keeps_one_llm_field():
    from pathlib import Path
    from jobfitengine_normalization.config import load_normalization_configs

    here = Path(__file__).resolve()
    cfg_path = next(
        p / "config" / "portals.example.yml"
        for p in here.parents
        if (p / "config" / "portals.example.yml").exists()
    )

    enh = load_enhancement_configs(cfg_path)
    assert "lever-palantir" in enh
    assert "seniority" in enh["lever-palantir"].fields
    assert enh["lever-palantir"].prompt_key == "enhancement/default"

    # The retained per-field llm example: `category` still uses strategy llm.
    norm = load_normalization_configs(cfg_path)
    category_strategies = [s.strategy for s in norm["lever-palantir"].fields["category"]]
    assert "llm" in category_strategies
