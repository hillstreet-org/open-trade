"""Market data orchestrator.

Responsibilities
----------------
1. Own the REST client and the WebSocket client.
2. Keep a bounded in-memory candle cache per (symbol, interval).
3. Run the data-quality gate on every history load.
4. Decide the degradation level and never lie about freshness.

Graceful degradation ladder
---------------------------
LIVE      WS connected, last tick fresh, REST healthy.
DEGRADED  WS reconnecting OR REST rate-limited, but cache is fresh enough.
STALE     no tick within ``ws_stale_after_seconds``; serving cache with a flag.
OFFLINE   no cache and no upstream; every read raises ``MarketDataUnavailable``.
"""

from __future__ import annotations

import logging
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Deque

from .binance_rest import BinanceAPIError, BinanceRESTClient, RateLimitExceeded
from .binance_ws import BinanceWebSocket
from .config import MarketConfig
from .models import (
    Candle,
    DataQualityReport,
    DegradationLevel,
    FeedStatus,
    OrderBookTop,
    Ticker,
)
from .offline import offline_candles, offline_ticker
from .validation import validate_candles

logger = logging.getLogger(__name__)


class MarketDataUnavailable(RuntimeError):
    """No live data and no usable cache."""


class MarketDataService:
    """Single entry point for all market data in Open Trade."""

    def __init__(self, config: MarketConfig | None = None) -> None:
        self.config = config or MarketConfig()
        self.rest = BinanceRESTClient(self.config)
        self.ws = BinanceWebSocket(
            self.config,
            on_ticker=self._on_ticker,
            on_candle=self._on_candle,
        )
        self._candles: dict[tuple[str, str], Deque[Candle]] = defaultdict(
            lambda: deque(maxlen=self.config.history_limit)
        )
        self._tickers: dict[str, Ticker] = {}
        self._books: dict[str, OrderBookTop] = {}
        self._quality: dict[tuple[str, str], DataQualityReport] = {}
        self._last_tick_at: datetime | None = None
        self._last_rest_at: datetime | None = None
        self._consecutive_failures = 0
        self._started = False

    # -- lifecycle ---------------------------------------------------------

    async def start(self) -> None:
        if self._started:
            return
        await self.rest.__aenter__()
        self._started = True
        await self.ws.start()
        logger.info("market data service started for %s", ", ".join(self.config.symbols))

    async def stop(self) -> None:
        await self.ws.stop()
        if self._started:
            await self.rest.__aexit__(None, None, None)
            self._started = False

    # -- stream handlers ---------------------------------------------------

    async def _on_ticker(self, ticker: Ticker) -> None:
        self._tickers[ticker.symbol] = ticker
        self._last_tick_at = ticker.received_at
        self._consecutive_failures = 0

    async def _on_candle(self, candle: Candle) -> None:
        series = self._candles[(candle.symbol, candle.interval)]
        if series and series[-1].open_time == candle.open_time:
            series[-1] = candle  # in-progress bar update
        else:
            series.append(candle)
        self._last_tick_at = candle.received_at

    # -- reads -------------------------------------------------------------

    async def get_tickers(self, symbols: list[str] | None = None) -> list[Ticker]:
        wanted = [s.upper() for s in (symbols or self.config.symbols)]
        missing = [s for s in wanted if s not in self._tickers]
        if missing:
            try:
                for ticker in await self.rest.ticker_24h(missing):
                    self._tickers[ticker.symbol] = ticker
                self._last_rest_at = datetime.now(timezone.utc)
                self._consecutive_failures = 0
            except (BinanceAPIError, RateLimitExceeded) as exc:
                self._consecutive_failures += 1
                logger.warning("ticker REST fallback failed: %s", exc)
        result = [self._tickers[s] for s in wanted if s in self._tickers]
        if not result:
            # Last resort: a clearly-labelled deterministic reference feed so the
            # dashboard renders instead of erroring. Never presented as live.
            logger.warning("no live tickers; serving offline reference feed")
            for symbol in wanted:
                self._tickers[symbol] = offline_ticker(symbol)
            result = [self._tickers[s] for s in wanted]
        return result

    async def get_candles(
        self,
        symbol: str,
        interval: str = "1h",
        *,
        limit: int = 300,
        force_refresh: bool = False,
    ) -> list[Candle]:
        symbol = symbol.upper()
        key = (symbol, interval)
        series = self._candles[key]
<<<<<<< HEAD
        # Refetch when the cache cannot satisfy the request. The old guard only
        # refetched below 50 bars, so a cache warmed by a small read (e.g. the
        # dashboard's 200-bar view) silently truncated a later, larger request
        # (e.g. a 1000-bar backtest) to whatever was already cached.
        if force_refresh or len(series) < min(limit, 1000):
=======
        if force_refresh or len(series) < min(limit, 50):
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
            try:
                fetched = await self.rest.klines(symbol, interval, limit=min(limit, 1000))
                series.clear()
                series.extend(fetched)
                self._quality[key] = validate_candles(
                    list(series),
                    max_gap_ratio=self.config.max_candle_gap_ratio,
                    outlier_zscore=self.config.outlier_zscore_threshold,
                    min_score=self.config.min_quality_score,
                )
                self._last_rest_at = datetime.now(timezone.utc)
                self._consecutive_failures = 0
            except (BinanceAPIError, RateLimitExceeded) as exc:
                self._consecutive_failures += 1
                logger.warning("candle REST fetch failed for %s %s: %s", symbol, interval, exc)
                if not series:
                    logger.warning("serving offline reference candles for %s %s", symbol, interval)
                    series.extend(offline_candles(symbol, interval, min(limit, 1000)))
                    self._quality[key] = validate_candles(
                        list(series),
                        max_gap_ratio=self.config.max_candle_gap_ratio,
                        outlier_zscore=self.config.outlier_zscore_threshold,
                        min_score=self.config.min_quality_score,
                    )
        return list(series)[-limit:]

    async def get_order_book(self, symbol: str) -> OrderBookTop:
        symbol = symbol.upper()
        try:
            book = await self.rest.depth(symbol)
            self._books[symbol] = book
            return book
        except (BinanceAPIError, RateLimitExceeded) as exc:
            if symbol in self._books:
                logger.warning("serving cached book for %s: %s", symbol, exc)
                return self._books[symbol]
            # No observed book and no observed price: refuse rather than invent
            # a spread around a synthetic price. Callers surface this as 503.
            logger.warning("no order book for %s: %s", symbol, exc)
            raise MarketDataUnavailable(
                f"no order book for {symbol}: upstream unreachable and no cache"
            ) from exc

    async def get_price(self, symbol: str) -> float:
        """Best *observed* last price: WS ticker, then REST, then last candle close.

        Raises ``MarketDataUnavailable`` when no price has actually been observed
        from the exchange. This is deliberately strict: a paper order must never
        fill at a price that never existed on the exchange, so the synthetic
        ``offline-reference`` feed is **not** an acceptable source here. Callers
        (``routers/portfolio.py``) turn this into a 503.

        The offline reference feed remains available through ``get_tickers`` and
        ``get_candles`` for dashboard rendering, where it is clearly labelled.
        """
        symbol = symbol.upper()

        # 1. A live WebSocket ticker is the freshest observed price.
        ticker = self._tickers.get(symbol)
        if ticker is not None and ticker.source != "offline-reference" and not self.ws.is_stale:
            return ticker.last_price

        # 2. Ask REST directly. Do NOT go through ``get_tickers``: that method
        #    falls back to the synthetic offline feed, which would silently
        #    reintroduce the defect this method exists to prevent.
        try:
            observed = await self.rest.ticker_24h([symbol])
            self._last_rest_at = datetime.now(timezone.utc)
            self._consecutive_failures = 0
            for t in observed:
                if t.symbol == symbol:
                    self._tickers[symbol] = t
                    return t.last_price
        except (BinanceAPIError, RateLimitExceeded) as exc:
            self._consecutive_failures += 1
            logger.warning("price REST fetch failed for %s: %s", symbol, exc)

        # 3. A cached candle close is a real observed price, just older.
        for interval in ("1m", "5m", "1h"):
            series = self._candles.get((symbol, interval))
            if series and series[-1].source != "offline-reference":
                return series[-1].close

        raise MarketDataUnavailable(
            f"no observed price for {symbol}: upstream unreachable and no live cache"
        )

    def quality_report(self, symbol: str, interval: str) -> DataQualityReport | None:
        return self._quality.get((symbol.upper(), interval))

    # -- health ------------------------------------------------------------

    def status(self) -> FeedStatus:
        ws_connected = self.ws.connected and not self.ws.is_stale
        rest_healthy = self._consecutive_failures < 3
        has_cache = bool(self._tickers) or any(self._candles.values())

        if ws_connected and rest_healthy:
            level = DegradationLevel.LIVE
            message = "live feed healthy"
        elif has_cache and (self.ws.connected or rest_healthy):
            level = DegradationLevel.DEGRADED
            message = "one source impaired; serving best available data"
        elif has_cache:
            level = DegradationLevel.STALE
            message = "no fresh upstream data; serving cached snapshot"
        else:
            level = DegradationLevel.OFFLINE
            message = "market data unavailable"

        if any(t.source == "offline-reference" for t in self._tickers.values()):
            level = DegradationLevel.STALE
            message = (
                "upstream exchange unreachable; showing offline reference data "
                "(not live market prices)"
            )

        return FeedStatus(
            level=level,
            rest_healthy=rest_healthy,
            ws_connected=ws_connected,
            last_tick_at=self._last_tick_at,
            last_rest_at=self._last_rest_at,
            reconnect_attempts=self.ws.reconnect_attempts,
            rate_limit_remaining=self.rest.limiter.remaining,
            consecutive_failures=self._consecutive_failures,
            message=message,
        )

    def snapshot(self) -> dict[str, object]:
        """Cheap dashboard payload: tickers + status, no upstream calls."""
        return {
            "status": self.status().to_dict(),
            "tickers": [t.to_dict() for t in self._tickers.values()],
            "server_time": datetime.now(timezone.utc).isoformat(),
        }
