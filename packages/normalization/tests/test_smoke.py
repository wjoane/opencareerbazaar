"""Smoke test: package imports cleanly."""

from __future__ import annotations


def test_package_imports() -> None:
    import opencareerbazaar_normalization

    assert opencareerbazaar_normalization.__name__ == "opencareerbazaar_normalization"
