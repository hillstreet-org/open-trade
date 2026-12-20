"""Typed market data models.

Every value that reaches the dashboard is traceable to one of these objects,
which carry their own provenance (source, received_at, quality).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DegradationLevel(str, Enum):
    """How much of the live feed is currently usable.

    LIVE      - WebSocket connected and fresh, REST healthy.
    DEGRADED  - one source is impaired (WS reconnecting, or REST rate-limited).
    STALE     - no fresh tick within the staleness window; cached data served.
    OFFLINE   - nothing usable; the UI must show an explicit offline banner.
    """

    LIVE = "live"
    DEGRADED = "degraded"
    STALE = "stale"
    OFFLINE = "offline"


@dataclass(slots=True)
class Candle:
    """A normalized OHLCV candle.

    ``open_time``/``close_time`` are timezone-aware UTC. ``is_closed`` is False
    for the in-progress candle so the simulation engine never fills against a
    bar that can still change.
    """

    symbol: str
    interval: str
    open_time: datetime
    close_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float = 0.0
    trades: int = 0
    is_closed: bool = True
    source: str = "binance-rest"
    received_at: datetime = field(default_factory=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "interval": self.interval,
            "open_time": self.open_time.isoformat(),
            "close_time": self.close_time.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "quote_volume": self.quote_volume,
            "trades": self.trades,
            "is_closed": self.is_closed,
            "source": self.source,
            "received_at": self.received_at.isoformat(),
        }


@dataclass(slots=True)
class Ticker:
    """24h rolling ticker snapshot."""

    symbol: str
    last_price: float
    price_change: float
    price_change_percent: float
    high_24h: float
    low_24h: float
    volume_24h: float
    quote_volume_24h: float
    source: str = "binance-rest"
    received_at: datetime = field(default_factory=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "last_price": self.last_price,
            "price_change": self.price_change,
            "price_change_percent": self.price_change_percent,
            "high_24h": self.high_24h,
            "low_24h": self.low_24h,
            "volume_24h": self.volume_24h,
            "quote_volume_24h": self.quote_volume_24h,
            "source": self.source,
            "received_at": self.received_at.isoformat(),
        }


@dataclass(slots=True)
class OrderBookTop:
    symbol: str
    best_bid: float
    best_ask: float
    bid_qty: float
    ask_qty: float
    source: str = "binance-rest"
    received_at: datetime = field(default_factory=utcnow)

    @property
    def mid_price(self) -> float:
        return (self.best_bid + self.best_ask) / 2

    @property
    def spread_bps(self) -> float:
        if self.mid_price <= 0:
            return 0.0
        return (self.best_ask - self.best_bid) / self.mid_price * 10_000

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "best_bid": self.best_bid,
            "best_ask": self.best_ask,
            "bid_qty": self.bid_qty,
            "ask_qty": self.ask_qty,
            "mid_price": self.mid_price,
            "spread_bps": round(self.spread_bps, 4),
            "source": self.source,
            "received_at": self.received_at.isoformat(),
        }


@dataclass(slots=True)
class DataQualityReport:
    """Result of the data-quality gate for one symbol/interval series."""

    symbol: str
    interval: str
    candle_count: int
    expected_count: int
    gap_count: int
    duplicate_count: int
    invalid_ohlc_count: int
    negative_volume_count: int
    outlier_count: int
    score: float
    passed: bool
    issues: list[str] = field(default_factory=list)
    checked_at: datetime = field(default_factory=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "interval": self.interval,
            "candle_count": self.candle_count,
            "expected_count": self.expected_count,
            "gap_count": self.gap_count,
            "duplicate_count": self.duplicate_count,
            "invalid_ohlc_count": self.invalid_ohlc_count,
            "negative_volume_count": self.negative_volume_count,
            "outlier_count": self.outlier_count,
            "score": round(self.score, 4),
            "passed": self.passed,
            "issues": self.issues,
            "checked_at": self.checked_at.isoformat(),
        }


@dataclass(slots=True)
class FeedStatus:
    """Health of the market data layer, surfaced on /health and the dashboard."""

    level: DegradationLevel = DegradationLevel.OFFLINE
    rest_healthy: bool = False
    ws_connected: bool = False
    last_tick_at: datetime | None = None
    last_rest_at: datetime | None = None
    reconnect_attempts: int = 0
    rate_limit_remaining: int = 0
    consecutive_failures: int = 0
    message: str = "market data layer not started"

    def to_dict(self) -> dict[str, Any]:
        return {
            "level": self.level.value,
            "rest_healthy": self.rest_healthy,
            "ws_connected": self.ws_connected,
            "last_tick_at": self.last_tick_at.isoformat() if self.last_tick_at else None,
            "last_rest_at": self.last_rest_at.isoformat() if self.last_rest_at else None,
            "reconnect_attempts": self.reconnect_attempts,
            "rate_limit_remaining": self.rate_limit_remaining,
            "consecutive_failures": self.consecutive_failures,
            "message": self.message,
        }
