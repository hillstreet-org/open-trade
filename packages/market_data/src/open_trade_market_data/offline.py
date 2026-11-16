"""Deterministic offline reference feed.

When the upstream exchange is unreachable (network egress blocked, geo-restriction,
maintenance), the dashboard must still render *something* honest. This module
produces a deterministic pseudo-random walk seeded per symbol, and every value it
emits is tagged ``source="offline-reference"`` so the UI can label it.

It is NOT a simulation of the market and must never be presented as live data.
"""

from __future__ import annotations

import hashlib
import math
from datetime import datetime, timedelta, timezone

from .models import Candle, Ticker
from .normalization import interval_to_ms

#: Anchor prices used only to make the offline chart look plausible.
ANCHORS: dict[str, float] = {
    "BTCUSDT": 96_500.0,
    "ETHUSDT": 3_180.0,
    "SOLUSDT": 198.0,
}


def _seed(symbol: str) -> int:
    return int(hashlib.sha256(symbol.encode()).hexdigest()[:8], 16)


def _walk(symbol: str, index: int) -> float:
    """Deterministic value at bar ``index``: two sine waves plus a hash jitter."""
    seed = _seed(symbol)
    anchor = ANCHORS.get(symbol, 100.0)
    phase = (seed % 1000) / 1000 * math.tau
    trend = math.sin(index / 37.0 + phase) * 0.045
    cycle = math.sin(index / 9.0 + phase * 2) * 0.012
    jitter = ((seed * (index + 7)) % 997) / 997 * 0.004 - 0.002
    return anchor * (1 + trend + cycle + jitter)


def offline_candles(symbol: str, interval: str, limit: int) -> list[Candle]:
    """Build a deterministic candle series ending at the current bar."""
    step = interval_to_ms(interval)
    now = datetime.now(timezone.utc)
    # Align the last bar to the interval boundary.
    last_open_ms = int(now.timestamp() * 1000) // step * step
    out: list[Candle] = []
    for i in range(limit):
        open_ms = last_open_ms - (limit - 1 - i) * step
        open_time = datetime.fromtimestamp(open_ms / 1000, tz=timezone.utc)
        close_time = datetime.fromtimestamp((open_ms + step - 1) / 1000, tz=timezone.utc)
        o = _walk(symbol, i)
        c = _walk(symbol, i + 1)
        hi = max(o, c) * 1.0035
        lo = min(o, c) * 0.9965
        vol = 100 + ((_seed(symbol) * (i + 3)) % 900)
        out.append(
            Candle(
                symbol=symbol,
                interval=interval,
                open_time=open_time,
                close_time=close_time,
                open=round(o, 8),
                high=round(hi, 8),
                low=round(lo, 8),
                close=round(c, 8),
                volume=float(vol),
                quote_volume=round(vol * c, 2),
                trades=int(vol),
                is_closed=close_time <= now,
                source="offline-reference",
            )
        )
    return out


def offline_ticker(symbol: str) -> Ticker:
    """A ticker derived from the same deterministic walk."""
    series = offline_candles(symbol, "1h", 25)
    last = series[-1].close
    first = series[0].open
    change = last - first
    return Ticker(
        symbol=symbol,
        last_price=last,
        price_change=round(change, 8),
        price_change_percent=round(change / first * 100, 4) if first else 0.0,
        high_24h=max(c.high for c in series),
        low_24h=min(c.low for c in series),
        volume_24h=sum(c.volume for c in series),
        quote_volume_24h=sum(c.quote_volume for c in series),
        source="offline-reference",
    )
