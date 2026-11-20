"""External market-data providers: CoinMarketCap and CoinGecko.

Why this exists
---------------
The trading engine's price feed is Binance's public market-data host. That is
fine for the three tracked pairs, but it is a single source: if Binance is
unreachable or rate-limits us, the dashboard has nothing to show and the
operator has no way to tell "the market is quiet" from "our feed is down".

This module adds two independent, keyed providers as a **read-only cross-check
and fallback**:

* **CoinMarketCap** — ``/v1/cryptocurrency/quotes/latest`` (Pro API).
* **CoinGecko** — ``/api/v3/simple/price`` (demo key).

Both are quote-only. Neither can place an order, move funds, or touch an
account: they are public price endpoints, and this module sends no order,
transfer or withdrawal request of any kind. That is structural, not a policy —
there is no code path here that could do it.

Design
------
* **A missing key is not an error, it is a disabled provider.** The API boots
  with no keys; the provider simply reports ``configured: false`` and is
  skipped. It never returns a fabricated price.
* **A failed call is a failure.** A non-2xx response or a malformed body raises
  :class:`ProviderError`; the caller decides whether to fall back. Nothing is
  silently swallowed into a zero.
* **Every price carries its source and timestamp**, so a value can always be
  traced to the provider and moment that produced it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

CMC_BASE_URL = "https://pro-api.coinmarketcap.com"
COINGECKO_BASE_URL = "https://api.coingecko.com/api/v3"
TIMEOUT_SECONDS = 15.0

#: Open Trade's tracked symbols are Binance-style pairs; the providers want
#: either a ticker symbol (CMC) or a CoinGecko id. This is the mapping.
CMC_SYMBOLS: dict[str, str] = {
    "BTCUSDT": "BTC",
    "ETHUSDT": "ETH",
    "SOLUSDT": "SOL",
}
COINGECKO_IDS: dict[str, str] = {
    "BTCUSDT": "bitcoin",
    "ETHUSDT": "ethereum",
    "SOLUSDT": "solana",
}


class ProviderError(RuntimeError):
    """A configured provider was called and did not return a usable price."""


@dataclass
class ProviderQuote:
    """One price, with the provider and moment that produced it."""

    symbol: str
    price_usd: Decimal
    source: str
    observed_at: datetime
    change_24h_pct: Decimal | None = None


def _dec(value: object) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def cmc_configured() -> bool:
    return bool(settings.coinmarketcap_api_key)


def coingecko_configured() -> bool:
    return bool(settings.coingecko_api_key)


async def fetch_coinmarketcap(symbols: list[str] | None = None) -> list[ProviderQuote]:
    """Latest USD quotes from CoinMarketCap.

    Raises :class:`ProviderError` when the key is missing or the call fails —
    the caller must not treat an empty list as "no data".
    """
    if not cmc_configured():
        raise ProviderError("CoinMarketCap is not configured (set COINMARKETCAP_API_KEY)")

    wanted = symbols or list(CMC_SYMBOLS)
    tickers = ",".join(CMC_SYMBOLS[s] for s in wanted if s in CMC_SYMBOLS)
    if not tickers:
        return []

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.get(
                f"{CMC_BASE_URL}/v1/cryptocurrency/quotes/latest",
                params={"symbol": tickers, "convert": "USD"},
                headers={
                    "X-CMC_PRO_API_KEY": settings.coinmarketcap_api_key or "",
                    "accept": "application/json",
                },
            )
    except httpx.HTTPError as exc:
        raise ProviderError(f"could not reach CoinMarketCap: {type(exc).__name__}") from exc

    if response.status_code >= 400:
        raise ProviderError(f"CoinMarketCap returned HTTP {response.status_code}")

    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError("CoinMarketCap returned a non-JSON body") from exc

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ProviderError("CoinMarketCap returned an unexpected payload shape")

    now = datetime.now(timezone.utc)
    out: list[ProviderQuote] = []
    for symbol in wanted:
        ticker = CMC_SYMBOLS.get(symbol)
        entry = data.get(ticker) if ticker else None
        if not isinstance(entry, dict):
            continue
        quote = (entry.get("quote") or {}).get("USD") if isinstance(entry.get("quote"), dict) else None
        if not isinstance(quote, dict):
            continue
        price = _dec(quote.get("price"))
        if price is None:
            continue
        out.append(
            ProviderQuote(
                symbol=symbol,
                price_usd=price,
                source="coinmarketcap",
                observed_at=now,
                change_24h_pct=_dec(quote.get("percent_change_24h")),
            )
        )
    return out


async def fetch_coingecko(symbols: list[str] | None = None) -> list[ProviderQuote]:
    """Latest USD quotes from CoinGecko's simple-price endpoint."""
    if not coingecko_configured():
        raise ProviderError("CoinGecko is not configured (set COINGECKO_API_KEY)")

    wanted = symbols or list(COINGECKO_IDS)
    ids = ",".join(COINGECKO_IDS[s] for s in wanted if s in COINGECKO_IDS)
    if not ids:
        return []

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.get(
                f"{COINGECKO_BASE_URL}/simple/price",
                params={
                    "ids": ids,
                    "vs_currencies": "usd",
                    "include_24hr_change": "true",
                    "x_cg_demo_api_key": settings.coingecko_api_key or "",
                },
                headers={"accept": "application/json"},
            )
    except httpx.HTTPError as exc:
        raise ProviderError(f"could not reach CoinGecko: {type(exc).__name__}") from exc

    if response.status_code >= 400:
        raise ProviderError(f"CoinGecko returned HTTP {response.status_code}")

    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError("CoinGecko returned a non-JSON body") from exc
    if not isinstance(payload, dict):
        raise ProviderError("CoinGecko returned an unexpected payload shape")

    now = datetime.now(timezone.utc)
    out: list[ProviderQuote] = []
    for symbol in wanted:
        cg_id = COINGECKO_IDS.get(symbol)
        entry = payload.get(cg_id) if cg_id else None
        if not isinstance(entry, dict):
            continue
        price = _dec(entry.get("usd"))
        if price is None:
            continue
        out.append(
            ProviderQuote(
                symbol=symbol,
                price_usd=price,
                source="coingecko",
                observed_at=now,
                change_24h_pct=_dec(entry.get("usd_24h_change")),
            )
        )
    return out


async def provider_status() -> dict:
    """Report each provider's configuration and, when configured, liveness.

    A configured provider is actually called, so ``ok: true`` means a real
    price came back — not that a key is merely present.
    """
    out: dict[str, dict] = {}
    for name, configured, fetch in (
        ("coinmarketcap", cmc_configured(), fetch_coinmarketcap),
        ("coingecko", coingecko_configured(), fetch_coingecko),
    ):
        if not configured:
            out[name] = {"configured": False, "ok": False, "detail": "no API key set"}
            continue
        try:
            quotes = await fetch()
        except ProviderError as exc:
            out[name] = {"configured": True, "ok": False, "detail": str(exc)}
            continue
        out[name] = {
            "configured": True,
            "ok": bool(quotes),
            "quotes": len(quotes),
            "sample": (
                {"symbol": quotes[0].symbol, "price_usd": str(quotes[0].price_usd)}
                if quotes
                else None
            ),
        }
    return out
