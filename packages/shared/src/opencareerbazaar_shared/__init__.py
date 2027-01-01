"""Cross-package shared utilities.

Import the submodules directly:

- ``opencareerbazaar_shared.text`` — stdlib-only string normalization and
  whitespace helpers. Importing this does NOT pull in rapidfuzz.
- ``opencareerbazaar_shared.fuzzy`` — rapidfuzz-backed fuzzy matching
  (``FuzzyStringMatcher`` + presets).

This module deliberately imports neither, so ``import
opencareerbazaar_shared.text`` stays dependency-light.
"""

from __future__ import annotations

__all__: list[str] = []
