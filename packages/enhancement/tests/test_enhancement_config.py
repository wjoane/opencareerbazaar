from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from opencareerbazaar_enhancement import EnhancementConfig, load_enhancement_config
from opencareerbazaar_normalization import ENHANCEMENT_FIELD_COERCERS, ConfigValidationError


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


def test_enhancement_config_rejects_coercible_field_without_prompt(monkeypatch):
    # A coercible field without a `normalization/<field>` prompt for the composer
    # must be rejected at config-load time rather than blowing up at runtime.
    monkeypatch.setitem(ENHANCEMENT_FIELD_COERCERS, "no_prompt_yet", str)
    with pytest.raises(ValueError, match="no 'normalization/<field>' prompt"):
        EnhancementConfig.model_validate(
            {"prompt_key": "enhancement/default", "fields": ["no_prompt_yet"]}
        )


def test_load_enhancement_config_reads_portal_block(tmp_path):
    doc = textwrap.dedent(
        """
        portals:
          - id: portal-a
            enhancement:
              prompt_key: enhancement/default
              fields: [seniority, remote_policy]
        """
    )
    p = tmp_path / "portals.yml"
    p.write_text(doc, encoding="utf-8")

    config = load_enhancement_config(p, "portal-a")
    assert config is not None
    assert config.fields == ["seniority", "remote_policy"]


def test_load_enhancement_config_absent_block_disables(tmp_path):
    doc = textwrap.dedent(
        """
        portals:
          - id: portal-a
        """
    )
    p = tmp_path / "portals.yml"
    p.write_text(doc, encoding="utf-8")
    assert load_enhancement_config(p, "portal-a") is None


def test_load_enhancement_config_portal_not_found(tmp_path):
    p = tmp_path / "portals.yml"
    p.write_text("portals: []", encoding="utf-8")
    assert load_enhancement_config(p, "nonexistent-portal") is None


def test_load_enhancement_config_malformed_block_raises(tmp_path):
    doc = textwrap.dedent(
        """
        portals:
          - id: portal-a
            enhancement:
              fields: [seniority]
        """
    )
    p = tmp_path / "portals.yml"
    p.write_text(doc, encoding="utf-8")
    with pytest.raises(ConfigValidationError):
        load_enhancement_config(p, "portal-a")


def test_load_enhancement_config_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_enhancement_config(tmp_path / "absent.yml", "portal-a")


def test_example_config_loads_without_error():
    here = Path(__file__).resolve()
    cfg_path = next(
        p / "config" / "portals.example.yml"
        for p in here.parents
        if (p / "config" / "portals.example.yml").exists()
    )

    # Verify the loader can read the config file without crashing
    # The result may be None if the portal doesn't have an enhancement block
    config = load_enhancement_config(cfg_path, "lever-palantir")
    assert config is None or hasattr(config, 'fields')
