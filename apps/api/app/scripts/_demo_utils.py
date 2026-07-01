"""Shared helpers for the demo scripts."""

from __future__ import annotations

import argparse
import os
from typing import Sequence

from jobfitengine_shared.logging import configure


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


def configure_logging(args: argparse.Namespace) -> None:
    configure(level=args.log_level, log_dir=os.environ.get("LOG_DIR", "logs"))
