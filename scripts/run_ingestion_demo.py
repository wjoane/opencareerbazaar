#!/usr/bin/env python3
"""End-to-end ingestion demo.

Loads `config/portals.example.yml` and runs full discovery + scraping for
every enabled portal against the live sources, writing raw artifact
envelopes under `data/raw/ingestion/{portal}/{yyyy}/{mm}/{dd}/...`.

The example config ships seven portals exercising every supported pattern:

  - lever-palantir       json_api discovery + json_api scraping
  - ashby-demo           json_api discovery (detail_select reuses board fetch)
  - realworkfromanywhere html discovery + page_param pagination + html scraping
  - workew               playwright discovery (click_button on a.load_more_jobs)
                         + html scraping (httpx)
  - actiris-brussels     playwright discovery (click_button) + html scraping
  - weworkremotely       rss_items discovery + rss_feed scraping (one HTTP req)
  - remotive             rss_items discovery + rss_feed scraping (one HTTP req)

Portals whose discovery uses the `playwright` driver require the optional
extra: `pip install opencareerbazaar-ingestion[playwright] && playwright install
chromium`.

Usage:

    python scripts/run_ingestion_demo.py
    python scripts/run_ingestion_demo.py --portal lever-palantir
    python scripts/run_ingestion_demo.py --config /path/to/portals.yml --out ./out

Exits non-zero if any selected portal yields zero successful scrapes.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow running from a clone without installing the packages.
_REPO_ROOT = Path(__file__).resolve().parent.parent
for _sub in ("shared", "ingestion"):
    _src = _REPO_ROOT / "packages" / _sub / "src"
    if _src.exists() and str(_src) not in sys.path:
        sys.path.insert(0, str(_src))

from opencareerbazaar_ingestion import (  # noqa: E402  (path manipulation above)
    FilesystemArtifactStore,
    HttpxClient,
    IngestionPipeline,
    load_portal_config,
)
from opencareerbazaar_shared.logging import configure, get_logger  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default=str(_REPO_ROOT / "config" / "portals.example.yml"),
        help="Path to portals.yml",
    )
    parser.add_argument(
        "--out",
        default=str(_REPO_ROOT / "data" / "raw" / "ingestion"),
        help="Directory where raw artifact envelopes are written",
    )
    parser.add_argument(
        "--portal",
        action="append",
        help="Restrict to a specific portal id (may be passed multiple times)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Python log level (default INFO)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    configure(level=args.log_level)
    log = get_logger("ingestion", "general")

    doc = load_portal_config(args.config)
    selected = doc.enabled_portals()
    if args.portal:
        wanted = set(args.portal)
        selected = [p for p in selected if p.id in wanted]
        missing = wanted - {p.id for p in doc.portals}
        if missing:
            log.error("unknown portal ids", ids=", ".join(sorted(missing)))
            return 2

    if not selected:
        log.error("no portals selected; check --portal and 'enabled: true' flags")
        return 2

    store = FilesystemArtifactStore(args.out)
    overall_ok = True

    with HttpxClient(timeout_seconds=30.0) as http:
        pipeline = IngestionPipeline(http=http, store=store)
        for portal in selected:
            portal_log = get_logger("ingestion", portal.id)
            portal_log.info("running full ingestion")
            result = pipeline.run_full(portal)

            portal_log.info(
                "portal run complete",
                discovered=result.discovered,
                scraped=result.scraped,
                partial=result.partial,
                failed=len(result.failures),
            )
            for snap in result.snapshots[:3]:
                portal_log.info("sample artifact", path=str(store.root / snap.storage_key))
            for failure in result.failures[:5]:
                portal_log.warn(
                    "scrape failure",
                    external_id=failure.listing.external_id,
                    error=failure.error,
                )
            if result.scraped == 0:
                overall_ok = False

    return 0 if overall_ok else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
