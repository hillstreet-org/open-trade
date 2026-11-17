"""Read-only Binance public market-data connector.

Scope and safety
----------------
This module talks **only** to Binance's public market-data hosts:

* REST  ``https://data-api.binance.vision``
* WS    ``wss://data-stream.binance.vision``

Both are the market-data-only endpoints Binance publishes for exactly this
purpose. There is no API key, no secret, no request signature and no
authentication header of any kind anywhere in this file. That is structural:
the code has no way to place an order, transfer, withdraw, subscribe to a
product or open a leveraged position, because it never authenticates and never
calls a signed or account-scoped path.

What it does provide
--------------------
* request scheduling (weight-aware token bucket + per-endpoint spacing)
* rate-limit handling (429 honours ``Retry-After``; 418 is a hard ban window)
* exponential backoff with full jitter, bounded retries
* explicit timeouts on every request
* strict schema validation of every payload before it is trusted
* deduplication of candles by ``(symbol, interval, open_time)``
* historical backfill with gap detection
* freshness monitoring per (endpoint, symbol)
* data-source attribution on every value
* structured error reporting
* a health snapshot suitable for ``/health`` and the dashboard
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any

import httpx

logger = logging.getLogger(__name__)

#: Public market-data-only hosts. Never the account-bearing api.binance.com.
PUBLIC_REST_BASE = "https://data-api.binance.vision"
PUBLIC_WS_BASE = "wss://data-stream.binance.vision/stream"

#: Attribution string stored next to every persisted value.
SOURCE_REST = "binance-public-rest"
SOURCE_WS = "binance-public-ws"

#: Request weights published by Binance for the spot market-data endpoints.
ENDPOINT_WEIGHTS: dict[str, int] = {
    "ping": 1,
    "time": 1,
    "ticker/price": 2,
    "ticker/24hr": 40,
    "klines": 2,
    "exchangeInfo": 20,
}

#: Minimum spacing between calls to the same endpoint, in seconds. Keeps a
#: burst of dashboard refreshes from turning into a burst of upstream calls.
ENDPOINT_MIN_INTERVAL: dict[str, float] = {
    "ping": 1.0,
    "time": 1.0,
    "ticker/price": 0.5,
    "ticker/24hr": 2.0,
    "klines": 0.2,
    "exchangeInfo": 30.0,
}

INTERVAL_MS: dict[str, int] = {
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


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def interval_to_ms(interval: str) -> int:
    try:
        return INTERVAL_MS[interval]
    except KeyError as exc:
        raise ValueError(f"unsupported interval: {interval!r}") from exc


def ms_to_dt(value: int | str) -> datetime:
    return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class PublicAPIError(RuntimeError):
    """Upstream returned a non-retryable error, or retries were exhausted."""

    def __init__(self, status: int, code: int | None, message: str, endpoint: str = "") -> None:
        super().__init__(f"binance public {endpoint or 'api'} {status} (code={code}): {message}")
        self.status = status
        self.code = code
        self.message = message
        self.endpoint = endpoint


class RateLimited(PublicAPIError):
    """429 or 418. ``retry_after`` is what the caller should wait."""

    def __init__(self, retry_after: float, *, banned: bool, endpoint: str = "") -> None:
        super().__init__(
            418 if banned else 429,
            None,
            f"rate limited (retry_after={retry_after}s, banned={banned})",
            endpoint,
        )
        self.retry_after = retry_after
        self.banned = banned


class SchemaError(ValueError):
    """A payload did not match the documented shape.

    Raised instead of coercing a missing or malformed field to zero: a silent
    zero in a price series is worse than a loud failure.
    """

    def __init__(self, endpoint: str, path: str, detail: str) -> None:
        super().__init__(f"{endpoint}: invalid {path}: {detail}")
        self.endpoint = endpoint
        self.path = path
        self.detail = detail


# ---------------------------------------------------------------------------
# Schema validation
# ---------------------------------------------------------------------------


def _require(obj: Any, key: str, endpoint: str, path: str = "") -> Any:
    if not isinstance(obj, dict):
        raise SchemaError(endpoint, path or "<root>", f"expected object, got {type(obj).__name__}")
    if key not in obj:
        raise SchemaError(endpoint, f"{path}.{key}".lstrip("."), "missing field")
    return obj[key]


def _decimal(value: Any, endpoint: str, path: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise SchemaError(endpoint, path, f"expected numeric string, got {value!r}")
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise SchemaError(endpoint, path, f"not a decimal: {value!r}") from exc
    if not parsed.is_finite():
        raise SchemaError(endpoint, path, f"non-finite decimal: {value!r}")
    return parsed


def _int(value: Any, endpoint: str, path: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise SchemaError(endpoint, path, f"not an integer: {value!r}") from exc


def validate_ticker_price(payload: Any) -> list[dict[str, Any]]:
    """Validate ``/api/v3/ticker/price`` (single object or list)."""
    rows = payload if isinstance(payload, list) else [payload]
    if not rows:
        raise SchemaError("ticker/price", "<root>", "empty payload")
    out: list[dict[str, Any]] = []
    for i, row in enumerate(rows):
        symbol = _require(row, "symbol", "ticker/price", f"[{i}]")
        if not isinstance(symbol, str) or not symbol.isalnum():
            raise SchemaError("ticker/price", f"[{i}].symbol", f"bad symbol {symbol!r}")
        price = _decimal(_require(row, "price", "ticker/price", f"[{i}]"), "ticker/price", f"[{i}].price")
        if price <= 0:
            raise SchemaError("ticker/price", f"[{i}].price", f"non-positive price {price}")
        out.append({"symbol": symbol.upper(), "price": price})
    return out


def validate_ticker_24h(payload: Any) -> list[dict[str, Any]]:
    rows = payload if isinstance(payload, list) else [payload]
    if not rows:
        raise SchemaError("ticker/24hr", "<root>", "empty payload")
    out: list[dict[str, Any]] = []
    for i, row in enumerate(rows):
        p = f"[{i}]"
        symbol = _require(row, "symbol", "ticker/24hr", p)
        out.append(
            {
                "symbol": str(symbol).upper(),
                "last_price": _decimal(_require(row, "lastPrice", "ticker/24hr", p), "ticker/24hr", f"{p}.lastPrice"),
                "price_change": _decimal(row.get("priceChange", "0"), "ticker/24hr", f"{p}.priceChange"),
                "price_change_pct": _decimal(
                    row.get("priceChangePercent", "0"), "ticker/24hr", f"{p}.priceChangePercent"
                ),
                "high_24h": _decimal(row.get("highPrice", "0"), "ticker/24hr", f"{p}.highPrice"),
                "low_24h": _decimal(row.get("lowPrice", "0"), "ticker/24hr", f"{p}.lowPrice"),
                "volume_24h": _decimal(row.get("volume", "0"), "ticker/24hr", f"{p}.volume"),
                "quote_volume_24h": _decimal(row.get("quoteVolume", "0"), "ticker/24hr", f"{p}.quoteVolume"),
                "open_time": _int(row.get("openTime", 0), "ticker/24hr", f"{p}.openTime"),
                "close_time": _int(row.get("closeTime", 0), "ticker/24hr", f"{p}.closeTime"),
            }
        )
    return out


#: WebSocket ``24hrTicker`` frames use short field names, unlike the REST
#: ``/ticker/24hr`` payload. Mapping them here keeps one normalized shape for
#: both transports instead of silently dropping every streamed ticker.
WS_TICKER_FIELDS: dict[str, str] = {
    "last_price": "c",
    "price_change": "p",
    "price_change_pct": "P",
    "high_24h": "h",
    "low_24h": "l",
    "volume_24h": "v",
    "quote_volume_24h": "q",
    "open_time": "O",
    "close_time": "C",
}


def validate_ticker_ws(payload: Any) -> dict[str, Any]:
    """Validate one streamed ``24hrTicker`` event and normalize it.

    The stream payload is a single object with short keys (``c``, ``p``, ``P``,
    ``h``, ``l``, ``v``, ``q``, ``O``, ``C``) plus the event time ``E``. The
    result matches :func:`validate_ticker_24h` so downstream code does not care
    which transport produced the row.
    """
    if not isinstance(payload, dict):
        raise SchemaError("24hrTicker", "<root>", f"expected object, got {type(payload).__name__}")
    symbol = _require(payload, "s", "24hrTicker", "<root>")
    if not isinstance(symbol, str) or not symbol.isalnum():
        raise SchemaError("24hrTicker", "s", f"bad symbol {symbol!r}")
    row: dict[str, Any] = {"symbol": symbol.upper()}
    for target, wire in WS_TICKER_FIELDS.items():
        raw = payload.get(wire)
        if raw is None:
            raise SchemaError("24hrTicker", wire, "missing field")
        if target in ("open_time", "close_time"):
            row[target] = _int(raw, "24hrTicker", wire)
        else:
            row[target] = _decimal(raw, "24hrTicker", wire)
    if row["last_price"] <= 0:
        raise SchemaError("24hrTicker", "c", f"non-positive price {row['last_price']}")
    row["event_time"] = _int(payload.get("E", 0), "24hrTicker", "E")
    return row


def validate_kline_row(raw: Any, symbol: str, interval: str, *, index: int = 0) -> dict[str, Any]:
    """Validate one kline array and return Decimal-typed fields.

    Wire shape::

        [openTime, open, high, low, close, volume, closeTime,
         quoteAssetVolume, numberOfTrades, takerBuyBase, takerBuyQuote, ignore]
    """
    p = f"[{index}]"
    if not isinstance(raw, (list, tuple)):
        raise SchemaError("klines", p, f"expected array, got {type(raw).__name__}")
    if len(raw) < 9:
        raise SchemaError("klines", p, f"expected >=9 fields, got {len(raw)}")

    open_time = _int(raw[0], "klines", f"{p}[0]")
    close_time = _int(raw[6], "klines", f"{p}[6]")
    if close_time < open_time:
        raise SchemaError("klines", f"{p}[6]", f"close_time {close_time} < open_time {open_time}")

    o = _decimal(raw[1], "klines", f"{p}[1]")
    h = _decimal(raw[2], "klines", f"{p}[2]")
    low = _decimal(raw[3], "klines", f"{p}[3]")
    c = _decimal(raw[4], "klines", f"{p}[4]")
    v = _decimal(raw[5], "klines", f"{p}[5]")
    qv = _decimal(raw[7], "klines", f"{p}[7]")
    trades = _int(raw[8], "klines", f"{p}[8]")

    if min(o, h, low, c) <= 0:
        raise SchemaError("klines", p, "non-positive OHLC value")
    if h < max(o, c) or low > min(o, c) or h < low:
        raise SchemaError("klines", p, f"OHLC invariant violated (o={o} h={h} l={low} c={c})")
    if v < 0 or qv < 0:
        raise SchemaError("klines", p, "negative volume")

    return {
        "symbol": symbol.upper(),
        "interval": interval,
        "open_time": ms_to_dt(open_time),
        "close_time": ms_to_dt(close_time),
        "open": o,
        "high": h,
        "low": low,
        "close": c,
        "volume": v,
        "quote_volume": qv,
        "trades": trades,
        "open_time_ms": open_time,
    }


def validate_klines(payload: Any, symbol: str, interval: str) -> list[dict[str, Any]]:
    if not isinstance(payload, list):
        raise SchemaError("klines", "<root>", f"expected array, got {type(payload).__name__}")
    return [validate_kline_row(row, symbol, interval, index=i) for i, row in enumerate(payload)]


def validate_exchange_info(payload: Any) -> dict[str, Any]:
    symbols = _require(payload, "symbols", "exchangeInfo")
    if not isinstance(symbols, list):
        raise SchemaError("exchangeInfo", "symbols", "expected array")
    parsed: list[dict[str, Any]] = []
    for i, row in enumerate(symbols):
        p = f"symbols[{i}]"
        name = _require(row, "symbol", "exchangeInfo", p)
        status = _require(row, "status", "exchangeInfo", p)
        base = _require(row, "baseAsset", "exchangeInfo", p)
        quote = _require(row, "quoteAsset", "exchangeInfo", p)
        filters = row.get("filters") or []
        if not isinstance(filters, list):
            raise SchemaError("exchangeInfo", f"{p}.filters", "expected array")
        parsed.append(
            {
                "symbol": str(name).upper(),
                "status": str(status),
                "base_asset": str(base),
                "quote_asset": str(quote),
                "is_spot_allowed": bool(row.get("isSpotTradingAllowed", False)),
                "filters": filters,
            }
        )
    return {
        "timezone": payload.get("timezone", "UTC"),
        "server_time": _int(payload.get("serverTime", 0), "exchangeInfo", "serverTime"),
        "symbols": parsed,
    }


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------


def dedupe_candles(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse duplicate candles, keeping the last observation per open_time.

    Binance can return the same open_time twice when a backfill page overlaps a
    live poll. Persisting both would double-count volume in every aggregate, so
    the key is ``(symbol, interval, open_time)`` and the later row wins.
    """
    seen: dict[tuple[str, str, datetime], dict[str, Any]] = {}
    for row in rows:
        key = (row["symbol"], row["interval"], row["open_time"])
        seen[key] = row
    return sorted(seen.values(), key=lambda r: (r["symbol"], r["interval"], r["open_time"]))


def find_candle_gaps(
    rows: Sequence[dict[str, Any]], interval: str
) -> list[tuple[datetime, datetime]]:
    """Return ``(gap_start, gap_end)`` pairs where candles are missing."""
    if len(rows) < 2:
        return []
    step = interval_to_ms(interval)
    ordered = sorted(rows, key=lambda r: r["open_time"])
    gaps: list[tuple[datetime, datetime]] = []
    for prev, cur in zip(ordered, ordered[1:]):
        delta = int((cur["open_time"] - prev["open_time"]).total_seconds() * 1000)
        if delta > step:
            gaps.append((prev["open_time"], cur["open_time"]))
    return gaps


# ---------------------------------------------------------------------------
# Scheduling & rate limiting
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class RequestScheduler:
    """Weight-aware token bucket plus per-endpoint minimum spacing.

    Two independent limits, because they fail differently: the bucket protects
    the per-minute IP budget, the spacing protects against a thundering herd of
    identical calls from concurrent dashboard requests.
    """

    capacity: int = 3000
    window_seconds: float = 60.0
    max_concurrency: int = 4
    _tokens: float = field(init=False)
    _updated_at: float = field(init=False)
    _last_call: dict[str, float] = field(init=False, default_factory=dict)
    _lock: asyncio.Lock = field(init=False, default_factory=asyncio.Lock)
    _sem: asyncio.Semaphore | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self._tokens = float(self.capacity)
        self._updated_at = time.monotonic()

    @property
    def refill_per_second(self) -> float:
        return self.capacity / self.window_seconds

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._updated_at
        if elapsed > 0:
            self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_per_second)
            self._updated_at = now

    @property
    def remaining(self) -> int:
        self._refill()
        return int(self._tokens)

    def _semaphore(self) -> asyncio.Semaphore:
        if self._sem is None:
            self._sem = asyncio.Semaphore(self.max_concurrency)
        return self._sem

    async def acquire(self, endpoint: str, weight: int, *, timeout: float = 30.0) -> None:
        if weight > self.capacity:
            raise ValueError(f"weight {weight} exceeds bucket capacity {self.capacity}")
        # The deadline must allow for the endpoint's own spacing: a 30s minimum
        # interval would otherwise always exceed a 30s acquire timeout and the
        # call would fail instead of simply waiting its turn.
        spacing = ENDPOINT_MIN_INTERVAL.get(endpoint, 0.0)
        deadline = time.monotonic() + timeout + spacing
        while True:
            async with self._lock:
                self._refill()
                now = time.monotonic()
                last = self._last_call.get(endpoint, 0.0)
                wait_spacing = max(0.0, spacing - (now - last))
                if self._tokens >= weight and wait_spacing <= 0:
                    self._tokens -= weight
                    self._last_call[endpoint] = now
                    return
                wait = max(wait_spacing, (weight - self._tokens) / self.refill_per_second)
            if time.monotonic() + wait > deadline:
                raise TimeoutError(f"scheduler could not grant {endpoint} weight={weight} in time")
            await asyncio.sleep(min(max(wait, 0.01), 1.0))

    def penalise(self, seconds: float) -> None:
        """Drain the bucket after a 429/418 so the next calls back off hard."""
        self._refill()
        self._tokens = max(0.0, self._tokens - self.refill_per_second * seconds)

    def concurrency(self) -> asyncio.Semaphore:
        return self._semaphore()


# ---------------------------------------------------------------------------
# Freshness & health
# ---------------------------------------------------------------------------


class Freshness(str, Enum):
    FRESH = "fresh"
    STALE = "stale"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class FreshnessMonitor:
    """Tracks the last successful observation per (endpoint, symbol)."""

    stale_after_seconds: float = 120.0
    _last_success: dict[str, datetime] = field(init=False, default_factory=dict)
    _last_error: dict[str, str] = field(init=False, default_factory=dict)

    @staticmethod
    def _key(endpoint: str, symbol: str | None) -> str:
        return f"{endpoint}:{symbol or '*'}"

    def record_success(self, endpoint: str, symbol: str | None = None) -> None:
        self._last_success[self._key(endpoint, symbol)] = utcnow()
        self._last_error.pop(self._key(endpoint, symbol), None)

    def record_error(self, endpoint: str, symbol: str | None, message: str) -> None:
        self._last_error[self._key(endpoint, symbol)] = message[:500]

    def last_success(self, endpoint: str, symbol: str | None = None) -> datetime | None:
        return self._last_success.get(self._key(endpoint, symbol))

    def age_seconds(self, endpoint: str, symbol: str | None = None) -> float | None:
        last = self.last_success(endpoint, symbol)
        if last is None:
            return None
        return (utcnow() - last).total_seconds()

    def status(self, endpoint: str, symbol: str | None = None) -> Freshness:
        age = self.age_seconds(endpoint, symbol)
        if age is None:
            return Freshness.UNKNOWN
        return Freshness.FRESH if age <= self.stale_after_seconds else Freshness.STALE

    def snapshot(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, last in sorted(self._last_success.items()):
            age = (utcnow() - last).total_seconds()
            out[key] = {
                "last_success_at": last.isoformat(),
                "age_seconds": round(age, 1),
                "status": Freshness.FRESH.value if age <= self.stale_after_seconds else Freshness.STALE.value,
                "last_error": self._last_error.get(key),
            }
        for key, err in self._last_error.items():
            out.setdefault(
                key,
                {"last_success_at": None, "age_seconds": None, "status": Freshness.UNKNOWN.value, "last_error": err},
            )
        return out


@dataclass(slots=True)
class ConnectorHealth:
    """Health of the public connector, surfaced on ``/health`` and the UI."""

    healthy: bool = False
    rest_reachable: bool = False
    ws_connected: bool = False
    last_rest_at: datetime | None = None
    last_ws_message_at: datetime | None = None
    consecutive_failures: int = 0
    total_requests: int = 0
    total_errors: int = 0
    rate_limit_events: int = 0
    circuit_open: bool = False
    scheduler_remaining: int = 0
    message: str = "connector not started"
    freshness: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "healthy": self.healthy,
            "rest_reachable": self.rest_reachable,
            "ws_connected": self.ws_connected,
            "last_rest_at": self.last_rest_at.isoformat() if self.last_rest_at else None,
            "last_ws_message_at": self.last_ws_message_at.isoformat() if self.last_ws_message_at else None,
            "consecutive_failures": self.consecutive_failures,
            "total_requests": self.total_requests,
            "total_errors": self.total_errors,
            "rate_limit_events": self.rate_limit_events,
            "circuit_open": self.circuit_open,
            "scheduler_remaining": self.scheduler_remaining,
            "message": self.message,
            "freshness": self.freshness,
            "read_only": True,
            "can_trade": False,
            "can_withdraw": False,
            "source": SOURCE_REST,
        }


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class PublicMarketConfig:
    rest_base_url: str = PUBLIC_REST_BASE
    ws_base_url: str = PUBLIC_WS_BASE
    timeout_seconds: float = 10.0
    max_retries: int = 4
    backoff_base_seconds: float = 0.5
    backoff_max_seconds: float = 20.0
    weight_per_minute: int = 3000
    max_concurrency: int = 4
    stale_after_seconds: float = 120.0
    user_agent: str = "open-trade/1.2 (read-only public market data)"


class PublicMarketClient:
    """Async read-only client for Binance's public market-data endpoints."""

    def __init__(
        self,
        config: PublicMarketConfig | None = None,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.config = config or PublicMarketConfig()
        self._client = client
        self._owns_client = client is None
        self.scheduler = RequestScheduler(
            capacity=self.config.weight_per_minute,
            max_concurrency=self.config.max_concurrency,
        )
        self.freshness = FreshnessMonitor(stale_after_seconds=self.config.stale_after_seconds)
        self.health = ConnectorHealth()
        self._failures = 0
        self._opened_at: float | None = None

    # -- lifecycle ---------------------------------------------------------

    async def __aenter__(self) -> "PublicMarketClient":
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.config.rest_base_url,
                timeout=httpx.Timeout(self.config.timeout_seconds),
                headers={"User-Agent": self.config.user_agent, "Accept": "application/json"},
            )
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("PublicMarketClient used outside its async context")
        return self._client

    # -- circuit breaker ---------------------------------------------------

    @property
    def circuit_open(self) -> bool:
        if self._opened_at is None:
            return False
        if time.monotonic() - self._opened_at >= 30.0:
            self._opened_at = None
            self._failures = 0
            return False
        return True

    def _record_success(self) -> None:
        self._failures = 0
        self._opened_at = None
        self.health.consecutive_failures = 0
        self.health.rest_reachable = True
        self.health.last_rest_at = utcnow()

    def _record_failure(self) -> None:
        self._failures += 1
        self.health.consecutive_failures = self._failures
        self.health.total_errors += 1
        if self._failures >= 5:
            self._opened_at = time.monotonic()

    # -- request core ------------------------------------------------------

    async def _request(
        self,
        endpoint: str,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        symbol: str | None = None,
    ) -> Any:
        if self.circuit_open:
            raise PublicAPIError(503, None, "circuit breaker open", endpoint)

        weight = ENDPOINT_WEIGHTS.get(endpoint, 1)
        await self.scheduler.acquire(endpoint, weight)
        self.health.total_requests += 1
        last_exc: Exception | None = None

        for attempt in range(self.config.max_retries + 1):
            try:
                async with self.scheduler.concurrency():
                    resp = await self.client.get(path, params=params or {})
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                self._record_failure()
                self.freshness.record_error(endpoint, symbol, f"transport: {exc}")
                await self._sleep_backoff(attempt)
                continue

            if resp.status_code in (429, 418):
                retry_after = _retry_after(resp)
                self.scheduler.penalise(retry_after)
                self._record_failure()
                self.health.rate_limit_events += 1
                self.freshness.record_error(endpoint, symbol, f"rate limited {resp.status_code}")
                raise RateLimited(retry_after, banned=resp.status_code == 418, endpoint=endpoint)

            if resp.status_code >= 500:
                last_exc = PublicAPIError(resp.status_code, None, resp.text[:200], endpoint)
                self._record_failure()
                self.freshness.record_error(endpoint, symbol, f"upstream {resp.status_code}")
                await self._sleep_backoff(attempt)
                continue

            if resp.status_code >= 400:
                body = _safe_json(resp)
                code = body.get("code") if isinstance(body, dict) else None
                msg = body.get("msg", resp.text[:200]) if isinstance(body, dict) else resp.text[:200]
                self._record_failure()
                self.freshness.record_error(endpoint, symbol, f"{resp.status_code}: {msg}")
                raise PublicAPIError(resp.status_code, code, str(msg), endpoint)

            self._record_success()
            self.freshness.record_success(endpoint, symbol)
            return resp.json()

        self.freshness.record_error(endpoint, symbol, f"retries exhausted: {last_exc}")
        raise PublicAPIError(503, None, f"exhausted retries: {last_exc}", endpoint)

    async def _sleep_backoff(self, attempt: int) -> None:
        delay = min(
            self.config.backoff_max_seconds,
            self.config.backoff_base_seconds * (2**attempt),
        )
        delay *= 0.5 + random.random()  # full jitter
        await asyncio.sleep(delay)

    # -- endpoints ---------------------------------------------------------

    async def ping(self) -> bool:
        try:
            await self._request("ping", "/api/v3/ping")
            return True
        except (PublicAPIError, TimeoutError):
            return False

    async def server_time(self) -> datetime:
        payload = await self._request("time", "/api/v3/time")
        return ms_to_dt(_require(payload, "serverTime", "time"))

    async def ticker_prices(self, symbols: Sequence[str] | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if symbols:
            params["symbols"] = json.dumps([s.upper() for s in symbols], separators=(",", ":"))
        raw = await self._request("ticker/price", "/api/v3/ticker/price", params)
        return validate_ticker_price(raw)

    async def tickers_24h(self, symbols: Sequence[str] | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if symbols:
            params["symbols"] = json.dumps([s.upper() for s in symbols], separators=(",", ":"))
        raw = await self._request("ticker/24hr", "/api/v3/ticker/24hr", params)
        return validate_ticker_24h(raw)

    async def klines(
        self,
        symbol: str,
        interval: str = "1h",
        *,
        limit: int = 500,
        start_time: int | None = None,
        end_time: int | None = None,
    ) -> list[dict[str, Any]]:
        interval_to_ms(interval)  # validate before spending a request
        params: dict[str, Any] = {
            "symbol": symbol.upper(),
            "interval": interval,
            "limit": max(1, min(limit, 1000)),
        }
        if start_time is not None:
            params["startTime"] = int(start_time)
        if end_time is not None:
            params["endTime"] = int(end_time)
        raw = await self._request("klines", "/api/v3/klines", params, symbol=symbol.upper())
        return validate_klines(raw, symbol, interval)

    async def exchange_info(self, symbols: Sequence[str] | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if symbols:
            params["symbols"] = json.dumps([s.upper() for s in symbols], separators=(",", ":"))
        raw = await self._request("exchangeInfo", "/api/v3/exchangeInfo", params)
        return validate_exchange_info(raw)

    # -- backfill ----------------------------------------------------------

    async def backfill_klines(
        self,
        symbol: str,
        interval: str,
        *,
        total: int = 1000,
        end_time: int | None = None,
        on_page: Callable[[list[dict[str, Any]]], Awaitable[None] | None] | None = None,
    ) -> dict[str, Any]:
        """Page backwards to collect ``total`` candles, deduplicated.

        Returns the candles plus a report of what was fetched, how many
        duplicates were collapsed and where the gaps are. A gap is reported,
        never filled with invented values.
        """
        step = interval_to_ms(interval)
        collected: list[dict[str, Any]] = []
        cursor = end_time
        pages = 0
        while len(collected) < total:
            want = min(1000, total - len(collected))
            batch = await self.klines(symbol, interval, limit=want, end_time=cursor)
            pages += 1
            if not batch:
                break
            collected = batch + collected
            if on_page is not None:
                result = on_page(batch)
                if asyncio.iscoroutine(result):
                    await result
            earliest = min(int(r["open_time_ms"]) for r in batch)
            cursor = earliest - 1
            if len(batch) < want:
                break
            if pages > 50:  # hard stop: 50k candles is already far beyond need
                break

        deduped = dedupe_candles(collected)[-total:]
        gaps = find_candle_gaps(deduped, interval)
        expected = 0
        if deduped:
            span = int((deduped[-1]["open_time"] - deduped[0]["open_time"]).total_seconds() * 1000)
            expected = span // step + 1
        return {
            "symbol": symbol.upper(),
            "interval": interval,
            "candles": deduped,
            "pages": pages,
            "fetched": len(collected),
            "duplicates_removed": len(collected) - len(deduped),
            "expected_count": expected,
            "gap_count": max(0, expected - len(deduped)),
            "gaps": [{"from": a.isoformat(), "to": b.isoformat()} for a, b in gaps],
            "source": SOURCE_REST,
            "complete": expected == len(deduped),
            "fetched_at": utcnow().isoformat(),
        }

    # -- health ------------------------------------------------------------

    def health_snapshot(self) -> dict[str, Any]:
        self.health.circuit_open = self.circuit_open
        self.health.scheduler_remaining = self.scheduler.remaining
        self.health.freshness = self.freshness.snapshot()
        self.health.healthy = (
            self.health.rest_reachable and not self.circuit_open and self.health.consecutive_failures < 3
        )
        if self.health.healthy:
            self.health.message = "public market data reachable"
        elif self.circuit_open:
            self.health.message = "circuit breaker open after repeated upstream failures"
        elif not self.health.rest_reachable:
            self.health.message = "no successful request yet"
        else:
            self.health.message = f"{self.health.consecutive_failures} consecutive failures"
        return self.health.to_dict()


def _retry_after(resp: httpx.Response) -> float:
    raw = resp.headers.get("Retry-After")
    if raw:
        with contextlib.suppress(ValueError):
            return max(1.0, float(raw))
    return 5.0


def _safe_json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except Exception:  # pragma: no cover - defensive
        return None


# ---------------------------------------------------------------------------
# Public WebSocket (market data only)
# ---------------------------------------------------------------------------


class PublicMarketStream:
    """Reconnecting public market-data stream.

    Uses ``data-stream.binance.vision`` — the market-data-only host. No user
    data stream, no listen key, no account events: those require authentication
    and are deliberately absent.
    """

    def __init__(
        self,
        symbols: Sequence[str],
        *,
        base_url: str = PUBLIC_WS_BASE,
        on_ticker: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
        on_candle: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
        ping_interval: float = 20.0,
        stale_after: float = 45.0,
        reconnect_base: float = 1.0,
        reconnect_max: float = 60.0,
    ) -> None:
        self.symbols = tuple(s.upper() for s in symbols)
        self.base_url = base_url
        self.on_ticker = on_ticker
        self.on_candle = on_candle
        self.ping_interval = ping_interval
        self.stale_after = stale_after
        self.reconnect_base = reconnect_base
        self.reconnect_max = reconnect_max
        self.connected = False
        self.reconnect_attempts = 0
        self.last_message_at: datetime | None = None
        self.messages = 0
        self.dropped = 0
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def stream_url(self) -> str:
        streams: list[str] = []
        for symbol in self.symbols:
            s = symbol.lower()
            streams.append(f"{s}@ticker")
            streams.append(f"{s}@kline_1m")
        return f"{self.base_url}?streams={'/'.join(streams)}"

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._run_forever(), name="binance-public-ws")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self.connected = False

    @property
    def is_stale(self) -> bool:
        if self.last_message_at is None:
            return True
        return (utcnow() - self.last_message_at).total_seconds() > self.stale_after

    async def _run_forever(self) -> None:
        while not self._stop.is_set():
            try:
                await self._connect_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reconnect on anything
                logger.warning("public ws error: %s", exc)
            finally:
                self.connected = False
            if self._stop.is_set():
                break
            await self._backoff()

    async def _backoff(self) -> None:
        self.reconnect_attempts += 1
        delay = min(self.reconnect_max, self.reconnect_base * (2 ** min(self.reconnect_attempts, 6)))
        delay *= 0.5 + random.random()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=delay)

    async def _connect_once(self) -> None:
        import websockets

        async with websockets.connect(
            self.stream_url(),
            ping_interval=self.ping_interval,
            ping_timeout=self.ping_interval,
            close_timeout=5,
            max_queue=1024,
        ) as ws:
            self.connected = True
            self.reconnect_attempts = 0
            logger.info("public ws connected: %d streams", len(self.symbols) * 2)
            while not self._stop.is_set():
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=self.stale_after)
                except asyncio.TimeoutError:
                    logger.warning("public ws silent for %.0fs, reconnecting", self.stale_after)
                    return
                self.last_message_at = utcnow()
                self.messages += 1
                await self._dispatch(raw)

    async def _dispatch(self, raw: str | bytes) -> None:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self.dropped += 1
            return
        data = payload.get("data", payload)
        event = data.get("e")
        try:
            if event == "24hrTicker" and self.on_ticker is not None:
                ticker = validate_ticker_ws(data)
                ticker["source"] = SOURCE_WS
                await _maybe_await(self.on_ticker, ticker)
            elif event == "kline" and self.on_candle is not None:
                k = data["k"]
                row = [k["t"], k["o"], k["h"], k["l"], k["c"], k["v"], k["T"], k.get("q", 0), k.get("n", 0)]
                candle = validate_kline_row(row, data["s"], k["i"])
                candle["is_closed"] = bool(k.get("x", False))
                candle["source"] = SOURCE_WS
                await _maybe_await(self.on_candle, candle)
        except (KeyError, SchemaError, ValueError) as exc:
            self.dropped += 1
            logger.debug("dropping malformed ws event %s: %s", event, exc)

    def status(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "reconnect_attempts": self.reconnect_attempts,
            "last_message_at": self.last_message_at.isoformat() if self.last_message_at else None,
            "stale": self.is_stale,
            "messages": self.messages,
            "dropped": self.dropped,
            "streams": len(self.symbols) * 2,
            "source": SOURCE_WS,
            "read_only": True,
        }


async def _maybe_await(handler: Callable[[Any], Awaitable[None] | None] | None, value: Any) -> None:
    if handler is None:
        return
    result = handler(value)
    if asyncio.iscoroutine(result):
        await result


# ---------------------------------------------------------------------------
# Freshness evaluation helper used by the scheduled job
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class FreshnessReport:
    symbol: str
    interval: str
    last_candle_at: datetime | None
    age_seconds: float | None
    status: Freshness
    expected_interval_seconds: int
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "interval": self.interval,
            "last_candle_at": self.last_candle_at.isoformat() if self.last_candle_at else None,
            "age_seconds": round(self.age_seconds, 1) if self.age_seconds is not None else None,
            "status": self.status.value,
            "expected_interval_seconds": self.expected_interval_seconds,
            "detail": self.detail,
        }


def evaluate_freshness(
    symbol: str,
    interval: str,
    last_candle_at: datetime | None,
    *,
    now: datetime | None = None,
    tolerance_intervals: float = 2.0,
) -> FreshnessReport:
    """Classify a candle series as fresh/stale/unknown.

    ``tolerance_intervals`` allows two missed bars before a series is called
    stale, which absorbs normal exchange jitter without hiding a real outage.
    """
    reference = now or utcnow()
    step = interval_to_ms(interval) / 1000
    if last_candle_at is None:
        return FreshnessReport(symbol, interval, None, None, Freshness.UNKNOWN, int(step), "no candles stored")
    if last_candle_at.tzinfo is None:
        last_candle_at = last_candle_at.replace(tzinfo=timezone.utc)
    age = (reference - last_candle_at).total_seconds()
    limit = step * tolerance_intervals
    status = Freshness.FRESH if age <= limit else Freshness.STALE
    detail = "" if status is Freshness.FRESH else f"last candle {age:.0f}s old (limit {limit:.0f}s)"
    return FreshnessReport(symbol, interval, last_candle_at, age, status, int(step), detail)


def next_candle_open_time(interval: str, now: datetime | None = None) -> datetime:
    """The open time of the next candle boundary — used to schedule updates."""
    reference = now or utcnow()
    step = interval_to_ms(interval)
    epoch_ms = int(reference.timestamp() * 1000)
    return ms_to_dt((epoch_ms // step + 1) * step)


def window_start(interval: str, count: int, now: datetime | None = None) -> datetime:
    """Start of a window of ``count`` candles ending at the current boundary."""
    reference = now or utcnow()
    step = interval_to_ms(interval)
    epoch_ms = int(reference.timestamp() * 1000)
    return ms_to_dt((epoch_ms // step) * step - step * (count - 1))


def to_decimal(value: Any) -> Decimal:
    """Decimal conversion that refuses to invent a value."""
    if isinstance(value, Decimal):
        return value
    if value is None:
        raise ValueError("cannot convert None to Decimal")
    return Decimal(str(value))


def utc_day_bounds(day: datetime) -> tuple[datetime, datetime]:
    start = day.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)
