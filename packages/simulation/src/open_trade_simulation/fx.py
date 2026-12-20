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


class LiveFXProvider:
    """Live PHP-per-USDT quote from a public, keyless endpoint.

    Two public sources are tried in order, and the first that answers wins:

    1. Binance P2P public advertisement search (``USDT`` -> ``PHP``). This is
       the closest thing to a real USDT/PHP price, because USDT is what the
       markets here are quoted in. The endpoint is a public search API: no key,
       no signature, no account.
    2. ``open.er-api.com`` USD->PHP, used as a cross-check and a fallback when
       P2P is unreachable.

    Whatever answers, the rate records *when it was observed* and *which source
    produced it*, and ``is_live=True``. If neither answers we raise, and
    ``FXConverter`` decides what to serve instead - it never silently pretends a
    stale rate is live.
    """

    def __init__(
        self,
        *,
        timeout_seconds: float = 8.0,
        median_rows: int = 10,
        http: Any | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.median_rows = median_rows
        self._http = http

    def _client(self) -> Any:
        if self._http is not None:
            return self._http
        import httpx  # imported lazily: the package is optional at import time

        return httpx.AsyncClient(timeout=self.timeout_seconds, follow_redirects=True)

    async def get_rate(self) -> FXRate:
        client = self._client()
        owned = self._http is None
        try:
            if owned:
                async with client as http:
                    return await self._quote(http)
            return await self._quote(client)
        finally:
            pass

    async def _quote(self, http: Any) -> FXRate:
        errors: list[str] = []

        p2p = await self._try_p2p(http, errors)
        if p2p is not None:
            return p2p

        fiat = await self._try_fiat(http, errors)
        if fiat is not None:
            return fiat

        raise RuntimeError("no live FX source answered: " + "; ".join(errors))

    async def _try_p2p(self, http: Any, errors: list[str]) -> FXRate | None:
        url = "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"
        body = {
            "page": 1,
            "rows": self.median_rows,
            "payTypes": [],
            "asset": "USDT",
            "fiat": "PHP",
            "tradeType": "SELL",
        }
        try:
            resp = await http.post(
                url,
                json=body,
                headers={"User-Agent": "open-trade-fx/1.0", "Content-Type": "application/json"},
            )
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001 - try the next source
            errors.append(f"binance-p2p: {type(exc).__name__}")
            return None

        data = payload.get("data") or []
        prices: list[Decimal] = []
        for row in data:
            adv = row.get("adv") or {}
            raw = adv.get("price")
            if raw is None:
                continue
            try:
                value = D(str(raw))
            except Exception:  # noqa: BLE001
                continue
            if value > ZERO:
                prices.append(value)
        if not prices:
            errors.append("binance-p2p: no quotes returned")
            return None

        prices.sort()
        median = prices[len(prices) // 2]
        return FXRate(
            php_per_usdt=median,
            observed_at=utcnow(),
            source="binance-p2p-usdt-php",
            is_live=True,
            note=f"Median of {len(prices)} public P2P sell advertisements.",
        )

    async def _try_fiat(self, http: Any, errors: list[str]) -> FXRate | None:
        url = "https://open.er-api.com/v6/latest/USD"
        try:
            resp = await http.get(url, headers={"User-Agent": "open-trade-fx/1.0"})
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"open.er-api: {type(exc).__name__}")
            return None

        if payload.get("result") not in (None, "success"):
            errors.append(f"open.er-api: {payload.get('result')}")
            return None
        raw = (payload.get("rates") or {}).get("PHP")
        if raw is None:
            errors.append("open.er-api: PHP rate missing")
            return None
        try:
            value = D(str(raw))
        except Exception:  # noqa: BLE001
            errors.append("open.er-api: PHP rate not a number")
            return None
        if value <= ZERO:
            errors.append("open.er-api: PHP rate not positive")
            return None

        return FXRate(
            php_per_usdt=value,
            observed_at=utcnow(),
            source="open.er-api-usd-php",
            is_live=True,
            note="USD/PHP reference rate; USDT is quoted as USD equivalent.",
        )


class FXConverter:
    """Converts between PHP and USDT, caching the last rate with its timestamp.

    Freshness rules, which the UI relies on:

    * A rate younger than ``max_age_seconds`` is served without a network call.
    * A failed refresh keeps the **last good rate and its original timestamp**,
      so the age shown to the user is the true age of the number. It is never
      re-stamped to "now" - that would be a lie about freshness.
    * Only when no rate has ever been obtained does a constant fallback appear,
      explicitly marked ``is_live=False`` with source ``fallback-constant``.
    """

    def __init__(
        self,
        provider: FXProvider | None = None,
        *,
        max_age_seconds: float = 300.0,
        fallback_php_per_usdt: Decimal | None = None,
    ) -> None:
        self.provider = provider or StaticFXProvider()
        self.max_age_seconds = max_age_seconds
        self.fallback_php_per_usdt = D(fallback_php_per_usdt) if fallback_php_per_usdt else D("58.50")
        self._last: FXRate | None = None

    def age_seconds(self) -> float | None:
        if self._last is None:
            return None
        return (utcnow() - self._last.observed_at).total_seconds()

    async def rate(self, *, force: bool = False) -> FXRate:
        age = self.age_seconds()
        if not force and self._last is not None and age is not None and age <= self.max_age_seconds:
            return self._last
        try:
            self._last = await self.provider.get_rate()
        except Exception:  # noqa: BLE001 - never let FX break trading
            if self._last is not None:
                # Keep the real observation time; the caller can see the age.
                return self._last
            self._last = FXRate(
                php_per_usdt=self.fallback_php_per_usdt,
                observed_at=utcnow(),
                source="fallback-constant",
                is_live=False,
                note="FX provider unavailable; using fallback constant.",
            )
        return self._last

    def status(self) -> dict[str, Any]:
        """Health/observability view of the FX feed."""
        age = self.age_seconds()
        return {
            "source": self._last.source if self._last else None,
            "is_live": bool(self._last.is_live) if self._last else False,
            "observed_at": self._last.observed_at.isoformat() if self._last else None,
            "age_seconds": round(age, 3) if age is not None else None,
            "stale": age is None or age > self.max_age_seconds,
        }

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
