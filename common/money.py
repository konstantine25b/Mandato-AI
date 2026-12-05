"""Money is an integer number of tetri everywhere inside the system.

Decimal GEL appears only at the edges (TBC-shaped APIs and the UI).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def to_minor(gel: float | int | str | Decimal) -> int:
    return int((Decimal(str(gel)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def to_gel(minor: int) -> float:
    return float(Decimal(minor) / 100)


def fmt(minor: int) -> str:
    return f"{Decimal(minor) / 100:.2f} ₾"
