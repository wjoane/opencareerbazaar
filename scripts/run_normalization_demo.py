#!/usr/bin/env python3
"""Demo: normalize every raw artifact in data/raw/ingestion/.

Symmetric to scripts/run_ingestion_demo.py. Reads raw envelopes from
disk, runs the normalization pipeline, and writes:

  data/processed/normalization/<portal>/<yyyy>/<mm>/<dd>/<external_id>/<snapshot_id>.json
  data/processed/normalization/_summary.json

The script never touches Postgres.

Usage:
    python scripts/run_normalization_demo.py
    python scripts/run_normalization_demo.py --portal lever-palantir
    python scripts/run_normalization_demo.py --in ./data/raw/ingestion --out ./tmp --limit 5
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

_REPO_ROOT = Path(__file__).resolve().parent.parent
for sub in ("shared", "ingestion", "normalization"):
    src = _REPO_ROOT / "packages" / sub / "src"
    if src.exists() and str(src) not in sys.path:
        sys.path.insert(0, str(src))

from opencareerbazaar_normalization import (  # noqa: E402
    NormalizationPipeline,
    load_normalization_configs,
)
from opencareerbazaar_normalization.extractors.enum_fuzzy import EnumFuzzyDefaults  # noqa: E402
from opencareerbazaar_shared.logging import configure, get_logger  # noqa: E402

NORMALIZER_VERSION = "0.1.0"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", default=str(_REPO_ROOT / "config" / "portals.example.yml"))
    p.add_argument("--in", dest="in_dir", default=str(_REPO_ROOT / "data" / "raw" / "ingestion"))
    p.add_argument(
        "--out", dest="out_dir", default=str(_REPO_ROOT / "data" / "processed" / "normalization")
    )
    p.add_argument("--portal", action="append")
    p.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Cap the number of artifacts processed per portal (handy when iterating)",
    )
    p.add_argument("--log-level", default="INFO")
    return p.parse_args()


def _iter_artifacts(in_dir: Path, portal: str) -> Iterable[Path]:
    return sorted((in_dir / portal).rglob("*.json"))


def main() -> int:
    args = parse_args()
    configure(level=args.log_level)
    log = get_logger("normalization", "general")

    configs = load_normalization_configs(args.config)
    in_dir = Path(args.in_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    selected_portals = sorted(configs.keys())
    if args.portal:
        selected_portals = [p for p in selected_portals if p in set(args.portal)]
    if not selected_portals:
        log.error("no portals selected")
        return 2

    pipeline = NormalizationPipeline(
        normalizer_version=NORMALIZER_VERSION,
        enum_fuzzy_defaults=EnumFuzzyDefaults(
            max_l_dist=int(os.getenv("FUZZY_ENUM_MAX_DIST", "1")),
            min_length=int(os.getenv("FUZZY_MIN_LENGTH", "5")),
        ),
    )
    summary: dict[str, dict[str, int | dict]] = {}
    overall_ok = True

    for portal in selected_portals:
        portal_log = get_logger("normalization", portal)
        artifacts = list(_iter_artifacts(in_dir, portal))
        if args.limit:
            artifacts = artifacts[: args.limit]
        if not artifacts:
            portal_log.warn("no artifacts found", portal=portal, path=str(in_dir / portal))
            continue

        counts = {"processed": 0, "completed": 0, "partial": 0, "failed": 0}
        strategy_hist: Counter[str] = Counter()
        validation_failure_hist: Counter[str] = Counter()

        for src in artifacts:
            try:
                envelope = json.loads(src.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                portal_log.error("invalid JSON", portal=portal, path=str(src), exc=exc)
                counts["failed"] += 1
                continue
            nv = pipeline.run(envelope=envelope, config=configs[portal])
            counts["processed"] += 1
            if nv.normalization_status.value == "completed":
                counts["completed"] += 1
            if nv.partial:
                counts["partial"] += 1
            if nv.normalization_status.value == "failed":
                counts["failed"] += 1
            for field, meta in nv.extraction_metadata.items():
                if field == "_meta":
                    continue
                strategy_hist[f"{field}::{meta.get('strategy', 'none')}"] += 1
                if meta.get("validation_status") in {"missing", "invalid"}:
                    validation_failure_hist[field] += 1

            rel = src.relative_to(in_dir / portal)
            dst = out_dir / portal / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(nv.model_dump_json(indent=2), encoding="utf-8")

        portal_log.info(
            "portal processed",
            portal=portal,
            processed=counts["processed"],
            completed=counts["completed"],
            partial=counts["partial"],
            failed=counts["failed"],
        )
        if counts["completed"] == 0:
            overall_ok = False
        summary[portal] = {
            **counts,
            "strategy_histogram": dict(strategy_hist),
            "validation_failure_histogram": dict(validation_failure_hist),
        }

    summary_path = out_dir / "_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "generated_at": datetime.now(tz=timezone.utc).isoformat(),
                "normalizer_version": NORMALIZER_VERSION,
                "portals": summary,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    log.info("summary written", path=str(summary_path))
    return 0 if overall_ok else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
