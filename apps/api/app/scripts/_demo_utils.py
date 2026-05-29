"""Shared helpers for the demo scripts."""

from __future__ import annotations

import argparse
import logging
from typing import Sequence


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
    parser.add_argument("--log-level", default="INFO")


def configure_logging(args: argparse.Namespace) -> None:
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
