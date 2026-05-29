"""Persisted ingestion demo for the dev compose stack.

Runs one synchronous full or incremental ingestion pass per selected
portal through the production-backed :class:`IngestionService`. Raw
artifacts are written to S3/MinIO via :func:`build_ingestion_service`
and ingestion state is persisted to Postgres exactly like the Celery
task does.

Typical container invocation:

    python -m app.scripts.ingest_demo
    python -m app.scripts.ingest_demo --portal lever-palantir
    python -m app.scripts.ingest_demo --config config/portals.example.yml
    python -m app.scripts.ingest_demo --mode incremental

Exit codes:

* ``0`` on success
* ``1`` when no selected portal yielded any successful scrape
* ``2`` on a CLI / configuration error (unknown portal, empty selection)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from jobfitengine_ingestion import load_portal_config

from app.core.config import settings
from app.scripts._demo_utils import add_common_args, configure_logging
from app.services.ingestion import build_ingestion_service

log = logging.getLogger(__name__)


def _default_output_root() -> Path:
    """Pick an output root the host can actually read.

    Inside the dev compose ``api`` container the host's ``./data``
    directory is bind-mounted at ``/data``. Outside the container
    (tests, direct host invocations) ``/data`` is absent and the
    operator expects the summary under ``./data/processed/...``
    relative to the working directory.
    """

    container_root = Path("/data")
    if container_root.is_dir():
        return container_root / "processed" / "ingestion"
    return Path("data") / "processed" / "ingestion"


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
    p.add_argument(
        "--mode",
        choices=("full", "incremental"),
        default="full",
        help="Discovery mode (default: full).",
    )
    add_common_args(p)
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
            log.error("Unknown portal id(s): %s", ", ".join(sorted(unknown)))
            return 2
        selected = [p for p in selected if p.id in wanted]

    if not selected:
        log.error(
            "No portals selected. Check --portal and the 'enabled: true' "
            "flags in %s.",
            args.config,
        )
        return 2

    service = build_ingestion_service()
    runs: list[dict[str, Any]] = []

    for portal in selected:
        log.info("Running %s ingestion for portal=%s", args.mode, portal.id)
        try:
            if args.mode == "full":
                summary = service.run_full_for_portal(portal)
            else:
                summary = service.run_incremental_for_portal(portal)
        except Exception as exc:  # noqa: BLE001
            log.error("portal=%s aborted: %s", portal.id, exc)
            runs.append(
                {
                    "portal_id": portal.id,
                    "mode": args.mode,
                    "status": "error",
                    "run_id": None,
                    "discovered": 0,
                    "scraped": 0,
                    "partial": 0,
                    "failed": 0,
                    "error": str(exc),
                }
            )
            continue
        runs.append(
            {
                "portal_id": summary.portal_id,
                "mode": summary.mode,
                "status": summary.status,
                "run_id": str(summary.run_id),
                "discovered": summary.discovered,
                "scraped": summary.scraped,
                "partial": summary.partial,
                "failed": summary.failed,
            }
        )
        log.info(
            "portal=%s discovered=%d scraped=%d partial=%d failed=%d",
            summary.portal_id,
            summary.discovered,
            summary.scraped,
            summary.partial,
            summary.failed,
        )

    out_root = Path(args.out) if args.out else _default_output_root()
    out_root.mkdir(parents=True, exist_ok=True)
    total_scraped = sum(r["scraped"] for r in runs)
    summary_doc = {
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "config_path": str(args.config),
        "mode": args.mode,
        "selected_portals": [p.id for p in selected],
        "total_scraped": total_scraped,
        "runs": runs,
    }
    summary_path = out_root / "_summary.json"
    summary_path.write_text(json.dumps(summary_doc, indent=2, sort_keys=True))
    log.info("summary at %s", summary_path)

    if total_scraped == 0:
        log.error(
            "Every selected portal scraped zero listings. "
            "Treating this as a failure."
        )
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
