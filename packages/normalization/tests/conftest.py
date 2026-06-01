"""Shared test fixtures for the normalization package."""

from __future__ import annotations

import sys
from pathlib import Path

_PKG_SRC = Path(__file__).resolve().parent.parent / "src"
if _PKG_SRC.exists() and str(_PKG_SRC) not in sys.path:
    sys.path.insert(0, str(_PKG_SRC))

_ING_SRC = Path(__file__).resolve().parent.parent.parent / "ingestion" / "src"
if _ING_SRC.exists() and str(_ING_SRC) not in sys.path:
    sys.path.insert(0, str(_ING_SRC))

_SHARED_SRC = Path(__file__).resolve().parent.parent.parent / "shared" / "src"
if _SHARED_SRC.exists() and str(_SHARED_SRC) not in sys.path:
    sys.path.insert(0, str(_SHARED_SRC))
