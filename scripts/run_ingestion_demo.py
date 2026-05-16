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
extra: `pip install jobfitengine-ingestion[playwright] && playwright install
chromium`.

Usage:

    python scripts/run_ingestion_demo.py
    python scripts/run_ingestion_demo.py --portal lever-palantir
    python scripts/run_ingestion_demo.py --config /path/to/portals.yml --out ./out

Exits non-zero if any selected portal yields zero successful scrapes.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

# Allow running from a clone without installing the package.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_PACKAGE_SRC = _REPO_ROOT / "packages" / "ingestion" / "src"
if _PACKAGE_SRC.exists() and str(_PACKAGE_SRC) not in sys.path:
    sys.path.insert(0, str(_PACKAGE_SRC))

from jobfitengine_ingestion import (  # noqa: E402  (path manipulation above)
    FilesystemArtifactStore,
    HttpxClient,
    IngestionPipeline,
    load_portal_config,
)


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
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    log = logging.getLogger("ingestion-demo")

    doc = load_portal_config(args.config)
    selected = doc.enabled_portals()
    if args.portal:
        wanted = set(args.portal)
        selected = [p for p in selected if p.id in wanted]
        missing = wanted - {p.id for p in doc.portals}
        if missing:
            log.error("Unknown portal id(s): %s", ", ".join(sorted(missing)))
            return 2

    if not selected:
        log.error("No portals selected. Check --portal and 'enabled: true' flags.")
        return 2

    store = FilesystemArtifactStore(args.out)
    overall_ok = True

    with HttpxClient(timeout_seconds=30.0) as http:
        pipeline = IngestionPipeline(http=http, store=store)
        for portal in selected:
            log.info("Running full ingestion for portal=%s", portal.id)
            result = pipeline.run_full(portal)

            log.info(
                "portal=%s discovered=%d scraped=%d partial=%d failed=%d",
                portal.id,
                result.discovered,
                result.scraped,
                result.partial,
                len(result.failures),
            )
            for snap in result.snapshots[:3]:
                log.info("  sample artifact: %s", store.root / snap.storage_key)
            for failure in result.failures[:5]:
                log.warning(
                    "  failure: external_id=%s error=%s",
                    failure.listing.external_id,
                    failure.error,
                )
            if result.scraped == 0:
                overall_ok = False

    return 0 if overall_ok else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
