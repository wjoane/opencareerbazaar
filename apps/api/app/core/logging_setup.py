"""Wire the shared logger from application settings + per-component env vars."""

from __future__ import annotations

import os
from pathlib import Path

from opencareerbazaar_shared.logging import component_levels_from_env, configure

from app.core.config import settings


def setup_logging(*, level: str | None = None, log_dir: str | Path | None = None) -> None:
    configure(
        level=level or settings.log_level,
        component_levels=component_levels_from_env(os.environ),
        log_dir=log_dir or settings.log_dir,
    )
