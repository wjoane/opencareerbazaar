"""Smoke test: package imports cleanly."""

from __future__ import annotations


def test_package_imports() -> None:
    import jobfitengine_deduplication

    assert jobfitengine_deduplication.__name__ == "jobfitengine_deduplication"
