#!/usr/bin/env python3
"""Backwards-compatible host wrapper for the dedup demo.

The canonical implementation lives in ``apps/api/app/scripts/dedup_demo.py``
and is invoked inside the API container via
``python -m app.scripts.dedup_demo``. This shim is kept so existing
callers — including ``tests/integration/test_dedup_e2e.py`` — that run
the script directly from the host continue to work without an import
path rewrite.

Usage from the repo root:

    python scripts/run_dedup_demo.py
    python scripts/run_dedup_demo.py --portal lever-palantir
    python scripts/run_dedup_demo.py --reset
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_APPS_API = _REPO_ROOT / "apps" / "api"
if str(_APPS_API) not in sys.path:
    sys.path.insert(0, str(_APPS_API))

from app.scripts.dedup_demo import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main())
