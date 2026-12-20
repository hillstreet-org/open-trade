"""Market data configuration.

Only public, unauthenticated Binance endpoints are used. No API key is ever
required or stored by this layer.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Markets tracked by Open Trade v1. Kept deliberately small: three liquid
#: USDT pairs whose depth is deep enough that simulated slippage is meaningful.
TRACKED_SYMBOLS: tuple[str, ...] = ("BTCUSDT", "ETHUSDT", "SOLUSDT")

#: Display form used by the dashboard.
SYMBOL_DISPLAY: dict[str, str] = {
    "BTCUSDT": "BTC/USDT",
    "ETHUSDT": "ETH/USDT",
    "SOLUSDT": "SOL/USDT",
}

SUPPORTED_INTERVALS: tuple[str, ...] = (
    "1m", "5m", "15m", "1h", "4h", "1d", "1w", "1M",
)


@dataclass(slots=True)
class MarketConfig:
    """Runtime knobs for the market data layer."""

    symbols: tuple[str, ...] = TRACKED_SYMBOLS
    rest_base_url: str = "https://api.binance.com"
    ws_base_url: str = "wss://stream.binance.com:9443/stream"

    # Rate limiting. Binance spot allows 6000 request-weight per minute per IP;
    # we budget well under it so a burst of dashboard refreshes cannot trip 429.
    rate_limit_weight_per_minute: int = 3000
    rate_limit_burst: int = 300

    # HTTP behaviour
    request_timeout_seconds: float = 10.0
    max_retries: int = 4
    backoff_base_seconds: float = 0.5
    backoff_max_seconds: float = 20.0

    # WebSocket behaviour
    ws_ping_interval_seconds: float = 20.0
    ws_reconnect_base_seconds: float = 1.0
    ws_reconnect_max_seconds: float = 60.0
    ws_stale_after_seconds: float = 45.0

    # Data quality
    max_candle_gap_ratio: float = 0.02  # >2% missing candles => degraded
    outlier_zscore_threshold: float = 8.0
    min_quality_score: float = 0.9

    # Degradation
    cache_ttl_seconds: float = 30.0
    history_limit: int = 1000

    extra: dict[str, str] = field(default_factory=dict)

    def display(self, symbol: str) -> str:
        return SYMBOL_DISPLAY.get(symbol, symbol)
