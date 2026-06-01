"""Cross-package shared utilities.

Import the submodules directly:

- ``jobfitengine_shared.text`` — stdlib-only string normalization and
  whitespace helpers. Importing this does NOT pull in rapidfuzz.
- ``jobfitengine_shared.fuzzy`` — rapidfuzz-backed fuzzy matching
  (``FuzzyStringMatcher`` + presets).

This module deliberately imports neither, so ``import
jobfitengine_shared.text`` stays dependency-light.
"""

from __future__ import annotations

__all__: list[str] = []
