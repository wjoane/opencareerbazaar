"""Force a full discovery scan for enabled portals.

Calls the ``run_portal_full_discovery`` Celery task directly (as a plain
function, not via ``.delay()``), so no broker or worker process is needed.
Portals run sequentially, one after another. Unlike ``ingest_demo.py``
(always incremental, since a full sweep now paginates a portal's board
unbounded), this script exists to run that unbounded full sweep on demand.

Typical container invocation:

    python -m app.scripts.full_scan
    python -m app.scripts.full_scan --portal lever-palantir
    python -m app.scripts.full_scan --config config/portals.yml

Exit codes:

* ``0`` on success
* ``1`` when any selected portal's discovery run raised
* ``2`` on a CLI / configuration error (unknown portal, empty selection)
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Sequence

from opencareerbazaar_ingestion import load_portal_config
from opencareerbazaar_shared.logging import get_logger

from app.scripts._demo_utils import (
    add_portal_filter_args,
    configure_logging,
    select_enabled_portals,
)
from app.workers.ingestion_tasks import run_portal_full_discovery

log = get_logger("ingestion", "general")


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    add_portal_filter_args(p)
    p.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO"))
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args)

    doc = load_portal_config(args.config)
    selected = select_enabled_portals(doc, args, log)
    if selected is None:
        return 2

    failed = 0
    for portal in selected:
        try:
            run_portal_full_discovery(portal.id)
        except Exception as exc:  # noqa: BLE001 - keep scanning remaining portals
            get_logger("ingestion", portal.id).error("full scan failed", exc=exc)
            failed += 1

    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
