"""Range validation helpers."""

from __future__ import annotations

from decimal import Decimal


def salary_in_range(
    value: float | Decimal | int,
    upper: float | Decimal | int = 10_000_000,
    *,
    lower: float | Decimal | int = 0,
) -> bool:
    try:
        v = Decimal(str(value))
    except Exception:  # noqa: BLE001
        return False
    return Decimal(str(lower)) <= v <= Decimal(str(upper))
