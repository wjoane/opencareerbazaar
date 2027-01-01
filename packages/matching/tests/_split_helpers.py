"""Deterministic holdout-split helpers shared by the ML test modules.

Mirrors :func:`opencareerbazaar_matching.training._holdout_bucket` so tests can
force specific ``cluster_id``s onto the train or holdout side without depending
on the trainer's private function.
"""

from __future__ import annotations

import hashlib


def holdout_bucket(cluster_id: str) -> float:
    return int(hashlib.sha256(cluster_id.encode("utf-8")).hexdigest()[:8], 16) / 0xFFFFFFFF


def deterministic_ids(
    prefix: str, count: int, *, holdout: bool, fraction: float = 0.2
) -> list[str]:
    """Return ``count`` cluster ids that land on the requested split side."""

    found: list[str] = []
    index = 0
    while len(found) < count:
        candidate = f"{prefix}-{index}"
        if (holdout_bucket(candidate) < fraction) is holdout:
            found.append(candidate)
        index += 1
    return found
