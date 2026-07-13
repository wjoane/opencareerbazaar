"""Deterministic overall-score computation.

The overall fit score is a weighted average of the applicable subscores.
``None`` dimensions (the job did not state them) and zero-weight dimensions
are dropped, and the remaining weights are renormalized so the result stays in
``[0, 1]``. All arithmetic is done with :class:`~decimal.Decimal` (floats are
converted via ``str``) so the same inputs always yield the same 3-decimal
result across machines.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .contracts import DIMENSIONS, MatchSubscores, MatchWeights

_QUANTUM = Decimal("0.001")


class NoScorableDimensionsError(ValueError):
    """Raised when no dimension can contribute to the overall score.

    Happens when every subscore is ``None`` or every subscore that is present
    carries a zero weight, so there is nothing to average.
    """


def compute_overall(subscores: MatchSubscores, weights: MatchWeights) -> Decimal:
    """Collapse per-dimension subscores into one deterministic overall score.

    Drops ``None`` and zero-weight dimensions, renormalizes the remaining
    weights, and quantizes the weighted average to three decimal places using
    ``ROUND_HALF_UP``.

    Raises:
        NoScorableDimensionsError: when no dimension is both present and
            weighted.
    """

    weighted_sum = Decimal(0)
    weight_total = Decimal(0)
    for dimension in DIMENSIONS:
        value = getattr(subscores, dimension)
        if value is None:
            continue
        weight = Decimal(str(getattr(weights, dimension)))
        if weight == 0:
            continue
        weighted_sum += weight * Decimal(str(value))
        weight_total += weight

    if weight_total == 0:
        raise NoScorableDimensionsError(
            "no subscore is both present and positively weighted"
        )

    return (weighted_sum / weight_total).quantize(_QUANTUM, rounding=ROUND_HALF_UP)


__all__ = ["NoScorableDimensionsError", "compute_overall"]
