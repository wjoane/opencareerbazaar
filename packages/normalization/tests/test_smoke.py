"""Smoke test: package imports cleanly."""

from __future__ import annotations


def test_package_imports() -> None:
    import jobfitengine_normalization

    assert jobfitengine_normalization.__name__ == "jobfitengine_normalization"
