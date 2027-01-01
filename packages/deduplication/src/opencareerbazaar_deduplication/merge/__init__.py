"""Merge strategies: turn N cluster members into one MergedCluster.

The default RecencyFillStrategy implements the spec §8.4 rules. The
protocol in ``base`` is intentionally minimal so future strategies
(consensus voting, learned ranking) can plug in unchanged.
"""

from __future__ import annotations

from .base import MergeStrategy
from .recency_fill import RecencyFillStrategy

__all__ = ["MergeStrategy", "RecencyFillStrategy"]
