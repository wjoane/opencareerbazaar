"""Make ``import opencareerbazaar_deduplication`` work without ``pip install -e``.

Docker images install the package; local dev installs are nice to skip.
"""

from __future__ import annotations

import sys
from pathlib import Path

_PKG_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_PKG_SRC) not in sys.path:
    sys.path.insert(0, str(_PKG_SRC))

_SHARED_SRC = Path(__file__).resolve().parent.parent.parent / "shared" / "src"
if str(_SHARED_SRC) not in sys.path:
    sys.path.insert(0, str(_SHARED_SRC))
