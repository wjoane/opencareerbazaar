"""Shared fixtures for the API test suite."""

from __future__ import annotations

import sys
from pathlib import Path

# Make ``import app.*`` work when pytest is invoked from the repo root.
# The Docker image installs the package; here we add the apps/api dir to
# ``sys.path`` so local pytest runs do not require ``pip install -e``.
_APPS_API = Path(__file__).resolve().parent.parent
if str(_APPS_API) not in sys.path:
    sys.path.insert(0, str(_APPS_API))
