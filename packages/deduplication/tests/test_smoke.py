"""Smoke test: package imports cleanly."""

from __future__ import annotations


def test_package_imports() -> None:
    import opencareerbazaar_deduplication

    assert opencareerbazaar_deduplication.__name__ == "opencareerbazaar_deduplication"
