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
]

__version__ = "0.1.0"
