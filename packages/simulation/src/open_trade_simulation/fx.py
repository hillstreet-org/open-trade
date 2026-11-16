"""FX conversion: PHP <-> USDT with explicit timestamps.

Why this exists: the account is funded in Philippine pesos (₱500 initial virtual
capital) but the markets are USDT-quoted. Every conversion therefore carries the
rate *and* the time it was observed, and the UI must show both. A rate without a
timestamp is a lie about freshness.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Protocol

from .money import D, ZERO, q2


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class FXRate:
    """A PHP-per-USDT rate with provenance."""

    php_per_usdt: Decimal
    observed_at: datetime
    source: str
    is_live: bool = False
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "php_per_usdt": str(self.php_per_usdt),
            "observed_at": self.observed_at.isoformat(),
            "source": self.source,
            "is_live": self.is_live,
            "note": self.note,
        }


@dataclass(slots=True)
class FXQuote:
    """A converted amount, carrying the rate that produced it."""

    amount: Decimal
    from_currency: str
    to_currency: str
    rate: FXRate
    converted_at: datetime = field(default_factory=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "amount": str(self.amount),
            "from_currency": self.from_currency,
            "to_currency": self.to_currency,
            "rate": self.rate.to_dict(),
            "converted_at": self.converted_at.isoformat(),
            "simulated": True,
        }


class FXProvider(Protocol):
    """Anything that can quote PHP per USDT."""

    async def get_rate(self) -> FXRate: ...


@dataclass(slots=True)
class StaticFXProvider:
    """Fixed reference rate.

    Used when no live FX source is configured. It is explicitly marked
    ``is_live=False`` so the dashboard can label conversions as indicative.
    """

    php_per_usdt: Decimal = D("58.50")
    source: str = "static-reference"

    async def get_rate(self) -> FXRate:
        return FXRate(
            php_per_usdt=self.php_per_usdt,
            observed_at=utcnow(),
            source=self.source,
            is_live=False,
            note="Indicative reference rate - not a live market quote.",
        )


class FXConverter:
    """Converts between PHP and USDT, caching the last rate with its timestamp."""

    def __init__(self, provider: FXProvider | None = None, *, max_age_seconds: float = 300.0) -> None:
        self.provider = provider or StaticFXProvider()
        self.max_age_seconds = max_age_seconds
        self._last: FXRate | None = None

    async def rate(self, *, force: bool = False) -> FXRate:
        if not force and self._last is not None:
            age = (utcnow() - self._last.observed_at).total_seconds()
            if age <= self.max_age_seconds:
                return self._last
        try:
            self._last = await self.provider.get_rate()
        except Exception:  # noqa: BLE001 - never let FX break trading
            if self._last is not None:
                return self._last
            self._last = FXRate(
                php_per_usdt=D("58.50"),
                observed_at=utcnow(),
                source="fallback-constant",
                is_live=False,
                note="FX provider unavailable; using fallback constant.",
            )
        return self._last

    async def php_to_usdt(self, amount_php: Decimal) -> FXQuote:
        rate = await self.rate()
        if rate.php_per_usdt <= ZERO:
            raise ValueError("invalid FX rate")
        return FXQuote(
            amount=q2(D(amount_php) / rate.php_per_usdt),
            from_currency="PHP",
            to_currency="USDT",
            rate=rate,
        )

    async def usdt_to_php(self, amount_usdt: Decimal) -> FXQuote:
        rate = await self.rate()
        return FXQuote(
            amount=q2(D(amount_usdt) * rate.php_per_usdt),
            from_currency="USDT",
            to_currency="PHP",
            rate=rate,
        )
