"""Decimal money helpers.

Floats are never used for money in this engine. Every balance, fee and P&L is a
``Decimal`` quantized at the boundary, so a backtest replayed twice produces
byte-identical output.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP, getcontext

# 28 significant digits is plenty for a paper-trading ledger and keeps
# intermediate division exact enough that rounding never compounds visibly.
getcontext().prec = 28

ZERO = Decimal("0")
ONE = Decimal("1")

Q2 = Decimal("0.01")      # quote currency (USDT / PHP) - 2 dp
Q8 = Decimal("0.00000001")  # base asset quantity - 8 dp


def D(value: object) -> Decimal:
    """Coerce to Decimal without going through binary float."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        return Decimal(repr(value))
    return Decimal(str(value))


def q2(value: object) -> Decimal:
    """Quantize to 2 decimal places, half-up (money)."""
    return D(value).quantize(Q2, rounding=ROUND_HALF_UP)


def q8(value: object) -> Decimal:
    """Quantize to 8 decimal places, rounding DOWN (never over-credit an asset)."""
    return D(value).quantize(Q8, rounding=ROUND_DOWN)


def pct(numerator: Decimal, denominator: Decimal) -> Decimal:
    """Percentage change, 0 when the denominator is zero."""
    if denominator == ZERO:
        return ZERO
    return (numerator / denominator) * Decimal("100")
