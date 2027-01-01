"""Shared helpers for the demo scripts."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Sequence

from opencareerbazaar_ingestion import PortalConfig, PortalConfigDocument
from opencareerbazaar_shared.logging import Logger, configure

from app.core.config import settings


def scope_label(portals: Sequence[str] | None) -> str:
    if not portals:
        return "any portal"
    return "portal(s) " + ",".join(sorted(portals))


def add_common_args(parser: argparse.ArgumentParser) -> None:
    """Add --out and --log-level args shared by all demo scripts."""
    parser.add_argument(
        "--out",
        default=None,
        help="Override output directory for _summary.json.",
    )
    parser.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO"))


def add_job_processing_args(
    parser: argparse.ArgumentParser,
    *,
    portal_help: str,
    retry_help: str,
) -> None:
    """Add --config/--portal/--limit/--retry-failed, shared by the
    normalize/enhance demo scripts (both drain a queued-jobs table)."""
    parser.add_argument(
        "--config",
        default=None,
        help="Path to portals.yml (default: settings.portals_config_path).",
    )
    parser.add_argument("--portal", action="append", dest="portals", help=portal_help)
    parser.add_argument("--limit", type=int, default=None, help="Process at most N queued jobs.")
    parser.add_argument("--retry-failed", action="store_true", default=False, help=retry_help)


def add_portal_filter_args(parser: argparse.ArgumentParser) -> None:
    """Add --config/--portal, shared by scripts that walk portals.yml portals."""
    parser.add_argument(
        "--config",
        default=settings.portals_config_path,
        help="Path to portals.yml (default: settings.portals_config_path).",
    )
    parser.add_argument(
        "--portal",
        action="append",
        dest="portals",
        help="Restrict to a specific portal id (may be passed multiple times).",
    )


def select_enabled_portals(
    doc: PortalConfigDocument, args: argparse.Namespace, log: Logger
) -> list[PortalConfig] | None:
    """Return the enabled portals honoring --portal, or None after logging why."""
    selected = doc.enabled_portals()
    if args.portals:
        wanted = set(args.portals)
        unknown = wanted - {p.id for p in doc.portals}
        if unknown:
            log.error("unknown portal ids", ids=", ".join(sorted(unknown)))
            return None
        selected = [p for p in selected if p.id in wanted]
    if not selected:
        log.error(
            "no portals selected; check --portal and the 'enabled: true' flags",
            config=str(args.config),
        )
        return None
    return selected


def write_summary(out_root: Path, summary: dict[str, Any], log: Logger) -> None:
    """Store the run summary as ``_summary.json`` and print it for the operator.

    The log facade writes to files only, so the terminal would otherwise stay empty.
    """
    out_root.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary, indent=2, sort_keys=True)
    path = out_root / "_summary.json"
    path.write_text(text)
    log.info("summary written", path=str(path))
    print(f"{text}\nSummary written to {path}")


def configure_logging(args: argparse.Namespace) -> None:
    configure(level=args.log_level, log_dir=os.environ.get("LOG_DIR", "logs"))
