"""Normalization of raw Binance payloads into typed models.

Binance returns numbers as strings and times as epoch milliseconds. Everything
is converted once, here, so no downstream module has to remember the wire
format. Malformed rows raise ``ValueError`` rather than silently becoming 0.0.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Sequence

from .models import Candle, OrderBookTop, Ticker

_INTERVAL_MS: dict[str, int] = {
    "1m": 60_000,
    "3m": 180_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h": 3_600_000,
    "2h": 7_200_000,
    "4h": 14_400_000,
    "6h": 21_600_000,
    "8h": 28_800_000,
    "12h": 43_200_000,
    "1d": 86_400_000,
    "3d": 259_200_000,
    "1w": 604_800_000,
}


def interval_to_ms(interval: str) -> int:
    """Convert a Binance interval string to milliseconds."""
    try:
        return _INTERVAL_MS[interval]
    except KeyError as exc:  # pragma: no cover - defensive
        raise ValueError(f"unsupported interval: {interval!r}") from exc


def _ms_to_dt(ms: int | str) -> datetime:
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc)


def _f(value: Any, field: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"non-numeric {field}: {value!r}") from exc


def normalize_kline(
    raw: Sequence[Any],
    symbol: str,
    interval: str,
    *,
    now: datetime | None = None,
    source: str = "binance-rest",
) -> Candle:
    """Normalize one Binance kline array.

    Wire shape (spot REST / kline WS payload):
        [openTime, open, high, low, close, volume, closeTime,
         quoteAssetVolume, numberOfTrades, takerBuyBase, takerBuyQuote, ignore]
    """
    if len(raw) < 9:
        raise ValueError(f"kline payload too short: {len(raw)} fields")

    open_time = _ms_to_dt(raw[0])
    close_time = _ms_to_dt(raw[6])
    candle = Candle(
        symbol=symbol.upper(),
        interval=interval,
        open_time=open_time,
        close_time=close_time,
        open=_f(raw[1], "open"),
        high=_f(raw[2], "high"),
        low=_f(raw[3], "low"),
        close=_f(raw[4], "close"),
        volume=_f(raw[5], "volume"),
        quote_volume=_f(raw[7], "quote_volume"),
        trades=int(raw[8]),
        source=source,
    )
    reference = now or datetime.now(timezone.utc)
    candle.is_closed = candle.close_time <= reference
    return candle


def normalize_ticker(raw: dict[str, Any], *, source: str = "binance-rest") -> Ticker:
    """Normalize a /api/v3/ticker/24hr payload."""
    return Ticker(
        symbol=str(raw["symbol"]).upper(),
        last_price=_f(raw["lastPrice"], "lastPrice"),
        price_change=_f(raw.get("priceChange", 0), "priceChange"),
        price_change_percent=_f(raw.get("priceChangePercent", 0), "priceChangePercent"),
        high_24h=_f(raw.get("highPrice", 0), "highPrice"),
        low_24h=_f(raw.get("lowPrice", 0), "lowPrice"),
        volume_24h=_f(raw.get("volume", 0), "volume"),
        quote_volume_24h=_f(raw.get("quoteVolume", 0), "quoteVolume"),
        source=source,
    )


def normalize_depth(raw: dict[str, Any], symbol: str, *, source: str = "binance-rest") -> OrderBookTop:
    """Normalize a /api/v3/depth payload to its top of book."""
    bids = raw.get("bids") or []
    asks = raw.get("asks") or []
    if not bids or not asks:
        raise ValueError(f"empty order book for {symbol}")
    best_bid, bid_qty = _f(bids[0][0], "bid"), _f(bids[0][1], "bid_qty")
    best_ask, ask_qty = _f(asks[0][0], "ask"), _f(asks[0][1], "ask_qty")
    if best_ask <= best_bid:
        raise ValueError(f"crossed book for {symbol}: bid={best_bid} ask={best_ask}")
    return OrderBookTop(
        symbol=symbol.upper(),
        best_bid=best_bid,
        best_ask=best_ask,
        bid_qty=bid_qty,
        ask_qty=ask_qty,
        source=source,
    )
