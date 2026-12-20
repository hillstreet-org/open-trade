"""Open Trade market data layer.

Public surface:
    MarketDataService  - orchestrator (REST history + WS live + degradation)
    BinanceRESTClient  - rate-limited public REST client
    BinanceWebSocket   - reconnecting public stream client
    validate_candles   - data-quality gate
    normalize_kline    - raw Binance payload -> Candle
"""

from .config import MarketConfig, TRACKED_SYMBOLS, SUPPORTED_INTERVALS
from .models import Candle, Ticker, OrderBookTop, DataQualityReport, FeedStatus, DegradationLevel
from .normalization import normalize_kline, normalize_ticker, normalize_depth, interval_to_ms
from .validation import validate_candles
from .rate_limit import TokenBucketRateLimiter
from .binance_rest import BinanceRESTClient, BinanceAPIError, RateLimitExceeded
from .binance_ws import BinanceWebSocket
from .service import MarketDataService, MarketDataUnavailable
from .public_api import (
    PUBLIC_REST_BASE,
    PUBLIC_WS_BASE,
    SOURCE_REST,
    SOURCE_WS,
    ConnectorHealth,
    Freshness,
    FreshnessMonitor,
    FreshnessReport,
    PublicAPIError,
    PublicMarketClient,
    PublicMarketConfig,
    PublicMarketStream,
    RateLimited,
    RequestScheduler,
    SchemaError,
    dedupe_candles,
    evaluate_freshness,
    find_candle_gaps,
    next_candle_open_time,
    validate_exchange_info,
    validate_kline_row,
    validate_klines,
    validate_ticker_24h,
    validate_ticker_price,
    window_start,
)

__all__ = [
    "MarketConfig",
    "TRACKED_SYMBOLS",
    "SUPPORTED_INTERVALS",
    "Candle",
    "Ticker",
    "OrderBookTop",
    "DataQualityReport",
    "FeedStatus",
    "DegradationLevel",
    "normalize_kline",
    "normalize_ticker",
    "normalize_depth",
    "interval_to_ms",
    "validate_candles",
    "TokenBucketRateLimiter",
    "BinanceRESTClient",
    "BinanceAPIError",
    "RateLimitExceeded",
    "BinanceWebSocket",
    "MarketDataService",
    "MarketDataUnavailable",
    # read-only public connector
    "PUBLIC_REST_BASE",
    "PUBLIC_WS_BASE",
    "SOURCE_REST",
    "SOURCE_WS",
    "ConnectorHealth",
    "Freshness",
    "FreshnessMonitor",
    "FreshnessReport",
    "PublicAPIError",
    "PublicMarketClient",
    "PublicMarketConfig",
    "PublicMarketStream",
    "RateLimited",
    "RequestScheduler",
    "SchemaError",
    "dedupe_candles",
    "evaluate_freshness",
    "find_candle_gaps",
    "next_candle_open_time",
    "validate_exchange_info",
    "validate_kline_row",
    "validate_klines",
    "validate_ticker_24h",
    "validate_ticker_price",
    "window_start",
]

__version__ = "0.1.0"
