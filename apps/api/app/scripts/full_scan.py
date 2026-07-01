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

from jobfitengine_ingestion import load_portal_config
from jobfitengine_shared.logging import get_logger

from app.core.config import settings
from app.scripts._demo_utils import configure_logging
from app.workers.ingestion_tasks import run_portal_full_discovery

log = get_logger("ingestion", "general")


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--config",
        default=settings.portals_config_path,
        help="Path to portals.yml (default: settings.portals_config_path).",
    )
    p.add_argument(
        "--portal",
        action="append",
        dest="portals",
        help="Restrict to a specific portal id (may be passed multiple times).",
    )
    p.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO"))
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args)

    doc = load_portal_config(args.config)
    selected = doc.enabled_portals()
    if args.portals:
        wanted = set(args.portals)
        unknown = wanted - {p.id for p in doc.portals}
        if unknown:
            log.error("unknown portal ids", ids=", ".join(sorted(unknown)))
            return 2
        selected = [p for p in selected if p.id in wanted]

    if not selected:
        log.error(
            "no portals selected; check --portal and the 'enabled: true' flags",
            config=str(args.config),
        )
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
