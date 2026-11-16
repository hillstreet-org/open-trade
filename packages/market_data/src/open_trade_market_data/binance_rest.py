"""Binance public REST client.

Design notes
------------
* Public endpoints only - no API key, no signing, no account access.
* Every call passes through a weight-aware token bucket.
* 429 (rate limited) and 418 (IP banned) are handled distinctly: 429 honours
  ``Retry-After`` and drains the bucket; 418 is treated as a hard stop for the
  ban window and surfaces as ``RateLimitExceeded`` so the service can degrade.
* 5xx and network errors retry with exponential backoff + jitter.
* A circuit breaker opens after repeated failures so a dead upstream does not
  turn every dashboard refresh into a 10-second hang.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any, Sequence

import httpx

from .config import MarketConfig
from .models import Candle, OrderBookTop, Ticker
from .normalization import normalize_depth, normalize_kline, normalize_ticker
from .rate_limit import TokenBucketRateLimiter

logger = logging.getLogger(__name__)

#: Approximate Binance request weights for the endpoints we use.
WEIGHTS: dict[str, int] = {
    "klines": 2,
    "ticker24h": 40,
    "depth": 5,
    "ping": 1,
    "exchangeInfo": 20,
}


class BinanceAPIError(RuntimeError):
    """Upstream returned a non-retryable error."""

    def __init__(self, status: int, code: int | None, message: str) -> None:
        super().__init__(f"binance {status} (code={code}): {message}")
        self.status = status
        self.code = code
        self.message = message


class RateLimitExceeded(RuntimeError):
    """We are rate limited or IP-banned; caller should degrade."""

    def __init__(self, retry_after: float, banned: bool = False) -> None:
        super().__init__(f"rate limited (retry_after={retry_after}s, banned={banned})")
        self.retry_after = retry_after
        self.banned = banned


class CircuitBreaker:
    """Minimal consecutive-failure circuit breaker."""

    def __init__(self, threshold: int = 5, reset_after: float = 30.0) -> None:
        self.threshold = threshold
        self.reset_after = reset_after
        self.failures = 0
        self.opened_at: float | None = None

    @property
    def is_open(self) -> bool:
        if self.opened_at is None:
            return False
        if time.monotonic() - self.opened_at >= self.reset_after:
            # half-open: allow one probe
            self.opened_at = None
            self.failures = 0
            return False
        return True

    def record_success(self) -> None:
        self.failures = 0
        self.opened_at = None

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = time.monotonic()


class BinanceRESTClient:
    """Async public REST client with rate limiting, retries and a breaker."""

    def __init__(self, config: MarketConfig | None = None, client: httpx.AsyncClient | None = None) -> None:
        self.config = config or MarketConfig()
        self._client = client
        self._owns_client = client is None
        self.limiter = TokenBucketRateLimiter(
            capacity=self.config.rate_limit_weight_per_minute,
            window_seconds=60.0,
        )
        self.breaker = CircuitBreaker()
        self.last_rest_at: float | None = None

    async def __aenter__(self) -> "BinanceRESTClient":
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.config.rest_base_url,
                timeout=self.config.request_timeout_seconds,
                headers={"User-Agent": "open-trade/0.1 (paper-trading)"},
            )
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("BinanceRESTClient used outside its async context")
        return self._client

    async def _request(self, path: str, params: dict[str, Any], weight: int) -> Any:
        if self.breaker.is_open:
            raise BinanceAPIError(503, None, "circuit breaker open")

        await self.limiter.acquire(weight)
        last_exc: Exception | None = None

        for attempt in range(self.config.max_retries + 1):
            try:
                resp = await self.client.get(path, params=params)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                self.breaker.record_failure()
                await self._sleep_backoff(attempt)
                continue

            if resp.status_code in (429, 418):
                retry_after = float(resp.headers.get("Retry-After", 5))
                self.limiter.penalise(retry_after)
                self.breaker.record_failure()
                raise RateLimitExceeded(retry_after, banned=resp.status_code == 418)

            if resp.status_code >= 500:
                last_exc = BinanceAPIError(resp.status_code, None, resp.text[:200])
                self.breaker.record_failure()
                await self._sleep_backoff(attempt)
                continue

            if resp.status_code >= 400:
                payload = _safe_json(resp)
                raise BinanceAPIError(
                    resp.status_code,
                    payload.get("code") if isinstance(payload, dict) else None,
                    payload.get("msg", resp.text[:200]) if isinstance(payload, dict) else resp.text[:200],
                )

            self.breaker.record_success()
            self.last_rest_at = time.time()
            return resp.json()

        raise BinanceAPIError(503, None, f"exhausted retries: {last_exc}")

    async def _sleep_backoff(self, attempt: int) -> None:
        delay = min(
            self.config.backoff_max_seconds,
            self.config.backoff_base_seconds * (2 ** attempt),
        )
        delay *= 0.5 + random.random()  # full jitter
        await asyncio.sleep(delay)

    # -- endpoints ---------------------------------------------------------

    async def ping(self) -> bool:
        try:
            await self._request("/api/v3/ping", {}, WEIGHTS["ping"])
            return True
        except (BinanceAPIError, RateLimitExceeded):
            return False

    async def server_time(self) -> int:
        payload = await self._request("/api/v3/time", {}, WEIGHTS["ping"])
        return int(payload["serverTime"])

    async def klines(
        self,
        symbol: str,
        interval: str = "1h",
        *,
        limit: int = 500,
        start_time: int | None = None,
        end_time: int | None = None,
    ) -> list[Candle]:
        """Fetch historical candles, oldest first."""
        params: dict[str, Any] = {
            "symbol": symbol.upper(),
            "interval": interval,
            "limit": min(limit, 1000),
        }
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        raw = await self._request("/api/v3/klines", params, WEIGHTS["klines"])
        return [normalize_kline(row, symbol, interval) for row in raw]

    async def klines_paged(
        self,
        symbol: str,
        interval: str = "1h",
        *,
        total: int = 1000,
        end_time: int | None = None,
    ) -> list[Candle]:
        """Fetch more than the 1000-candle per-request cap by paging backwards."""
        collected: list[Candle] = []
        cursor = end_time
        while len(collected) < total:
            batch = await self.klines(
                symbol, interval, limit=min(1000, total - len(collected)), end_time=cursor
            )
            if not batch:
                break
            collected = batch + collected
            cursor = int(batch[0].open_time.timestamp() * 1000) - 1
            if len(batch) < 2:
                break
        return collected[-total:]

    async def ticker_24h(self, symbols: Sequence[str] | None = None) -> list[Ticker]:
        params: dict[str, Any] = {}
        if symbols and len(symbols) == 1:
            params["symbol"] = symbols[0].upper()
        elif symbols:
            params["symbols"] = "[" + ",".join(f'"{s.upper()}"' for s in symbols) + "]"
        raw = await self._request("/api/v3/ticker/24hr", params, WEIGHTS["ticker24h"])
        rows = raw if isinstance(raw, list) else [raw]
        return [normalize_ticker(row) for row in rows]

    async def depth(self, symbol: str, limit: int = 5) -> OrderBookTop:
        raw = await self._request(
            "/api/v3/depth", {"symbol": symbol.upper(), "limit": limit}, WEIGHTS["depth"]
        )
        return normalize_depth(raw, symbol)

    async def exchange_info(self) -> dict[str, Any]:
        return await self._request("/api/v3/exchangeInfo", {}, WEIGHTS["exchangeInfo"])


def _safe_json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except Exception:  # pragma: no cover - defensive
        return None
