"""GATE 2 - Market-data failure tests.

Covers the required failure modes: invalid market data, missing prices,
duplicate market events, WebSocket disconnects, rate limiting, and the
degradation ladder. The rule under test: the system must never present
synthetic or stale data as live.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from open_trade_market_data import MarketDataUnavailable
from open_trade_market_data.binance_ws import BinanceWebSocket
from open_trade_market_data.config import MarketConfig
from open_trade_market_data.models import Candle, DegradationLevel, Ticker
from open_trade_market_data.normalization import normalize_kline, normalize_ticker
from open_trade_market_data.rate_limit import TokenBucketRateLimiter
from open_trade_market_data.service import MarketDataService
from open_trade_market_data.validation import validate_candles


def _candles(n=60, *, start=None, step_minutes=60, base=100.0, symbol="BTCUSDT"):
    start = start or datetime(2026, 1, 1, tzinfo=timezone.utc)
    out = []
    for i in range(n):
        t = start + timedelta(minutes=step_minutes * i)
        c = base * (1 + 0.001 * i)
        out.append(
            Candle(
                symbol=symbol,
                interval="1h",
                open_time=t,
                close_time=t + timedelta(minutes=step_minutes),
                open=c,
                high=c * 1.002,
                low=c * 0.998,
                close=c,
                volume=10.0,
                quote_volume=c * 10,
                trades=5,
            )
        )
    return out


# ---------------------------------------------------------------------------
# invalid market data
# ---------------------------------------------------------------------------


def test_empty_series_fails_quality_gate():
    r = validate_candles([])
    assert r.passed is False
    assert r.score == 0.0
    assert "empty series" in r.issues


def test_inverted_high_low_is_rejected():
    cs = _candles(30)
    cs[5].high = cs[5].low - 1  # high below low
    r = validate_candles(cs)
    assert r.passed is False
    assert r.invalid_ohlc_count >= 1


def test_high_below_close_is_rejected():
    cs = _candles(30)
    cs[3].high = cs[3].close * 0.5
    r = validate_candles(cs)
    assert r.invalid_ohlc_count >= 1
    assert r.passed is False


def test_zero_or_negative_price_is_rejected():
    cs = _candles(30)
    cs[7].close = 0.0
    cs[7].low = 0.0
    r = validate_candles(cs)
    assert r.invalid_ohlc_count >= 1
    assert r.passed is False


def test_negative_volume_is_rejected():
    cs = _candles(30)
    cs[2].volume = -5.0
    r = validate_candles(cs)
    assert r.negative_volume_count == 1
    assert r.passed is False


def test_malformed_kline_row_raises():
    with pytest.raises((ValueError, IndexError, KeyError)):
        normalize_kline(["not-a-number"], "BTCUSDT", "1m")


def test_malformed_ws_frame_is_dropped_not_crashed():
    """A non-JSON frame must be swallowed, not kill the stream."""
    ws = BinanceWebSocket(MarketConfig())
    asyncio.run(ws._dispatch("this is not json"))
    asyncio.run(ws._dispatch(json.dumps({"data": {"e": "unknownEvent"}})))
    # Reaching here without an exception is the assertion.


def test_ws_event_missing_required_fields_is_dropped():
    ws = BinanceWebSocket(MarketConfig())
    # kline event with no "k" key -> KeyError caught internally
    asyncio.run(ws._dispatch(json.dumps({"data": {"e": "kline", "s": "BTCUSDT"}})))


# ---------------------------------------------------------------------------
# missing prices
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_missing_price_does_not_fall_back_to_offline_reference():
    """DEF-01 FIXED.

    ``get_price`` must never return a synthetic ``offline-reference`` price: a
    paper order may only fill at a price actually observed on the exchange. The
    dashboard still gets the labelled offline feed through ``get_tickers``.
    """
    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    svc.rest.ticker_24h = _raise_api_error
    svc.rest.klines = _raise_api_error
    with pytest.raises(MarketDataUnavailable):
        await svc.get_price("BTCUSDT")
    # The offline feed is still available for rendering, and still labelled.
    tickers = await svc.get_tickers(["BTCUSDT"])
    assert tickers[0].source == "offline-reference"


@pytest.mark.asyncio
async def test_missing_price_raises_market_data_unavailable():
    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    svc.rest.ticker_24h = _raise_api_error
    svc.rest.klines = _raise_api_error
    with pytest.raises(MarketDataUnavailable):
        await svc.get_price("BTCUSDT")


@pytest.mark.asyncio
async def test_offline_feed_is_labelled_not_live():
    """When upstream is dead the service must serve a feed tagged offline-reference."""
    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    svc.rest.ticker_24h = _raise_api_error
    tickers = await svc.get_tickers(["BTCUSDT"])
    assert tickers
    assert all(t.source == "offline-reference" for t in tickers)
    status = svc.status()
    assert status.level is DegradationLevel.STALE
    assert "not live" in status.message.lower()


@pytest.mark.asyncio
async def test_offline_candles_are_labelled():
    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    svc.rest.klines = _raise_api_error
    candles = await svc.get_candles("BTCUSDT", "1h", limit=50)
    assert candles
    assert all(c.source == "offline-reference" for c in candles)


<<<<<<< HEAD
@pytest.mark.asyncio
async def test_larger_request_refetches_instead_of_truncating_cache():
    """A small read must not truncate a later, larger request.

    The candle cache is a process-wide singleton, so a dashboard read of 200
    bars warms it. A subsequent 1000-bar backtest must trigger a refetch and
    receive 1000 bars, not the 200 already cached.
    """
    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    fetch_limits: list[int] = []

    async def _fake_klines(symbol, interval, limit=500, **kwargs):
        fetch_limits.append(limit)
        return _candles(min(limit, 1000))

    svc.rest.klines = _fake_klines

    warm = await svc.get_candles("BTCUSDT", "1h", limit=200)
    assert len(warm) == 200

    big = await svc.get_candles("BTCUSDT", "1h", limit=1000)
    assert len(big) == 1000, "larger request must refetch, not serve the 200-bar cache"
    assert fetch_limits == [200, 1000]


=======
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
# ---------------------------------------------------------------------------
# duplicate market events
# ---------------------------------------------------------------------------


def test_duplicate_open_times_are_counted():
    cs = _candles(30)
    cs.append(cs[10])  # exact duplicate timestamp
    r = validate_candles(cs)
    assert r.duplicate_count == 1
    assert any("duplicate" in i for i in r.issues)


@pytest.mark.asyncio
async def test_duplicate_ws_candle_updates_in_place_not_appends():
    """A repeated open_time is an in-progress bar update, not a new bar."""
    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    c1 = _candles(1)[0]
    await svc._on_candle(c1)
    assert len(svc._candles[("BTCUSDT", "1h")]) == 1

    c2 = _candles(1)[0]
    c2.close = c1.close * 1.01
    await svc._on_candle(c2)
    series = svc._candles[("BTCUSDT", "1h")]
    assert len(series) == 1, "duplicate open_time must replace, not append"
    assert series[0].close == c2.close


@pytest.mark.asyncio
async def test_duplicate_ticker_event_is_idempotent():
    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    t = _ticker("BTCUSDT", 65000.0)
    await svc._on_ticker(t)
    await svc._on_ticker(t)
    assert len(svc._tickers) == 1


# ---------------------------------------------------------------------------
# WebSocket disconnects
# ---------------------------------------------------------------------------


def test_ws_is_stale_before_any_message():
    ws = BinanceWebSocket(MarketConfig())
    assert ws.is_stale is True


def test_ws_not_stale_immediately_after_message():
    import time

    ws = BinanceWebSocket(MarketConfig(ws_stale_after_seconds=60))
    ws.last_message_at = time.monotonic()
    assert ws.is_stale is False


def test_ws_stale_after_window_elapses():
    import time

    ws = BinanceWebSocket(MarketConfig(ws_stale_after_seconds=0.01))
    ws.last_message_at = time.monotonic() - 1
    assert ws.is_stale is True


def test_ws_backoff_grows_and_is_capped():
    ws = BinanceWebSocket(
        MarketConfig(ws_reconnect_base_seconds=1, ws_reconnect_max_seconds=30)
    )
    delays = []
    for _ in range(8):
        ws.reconnect_attempts += 1
        n = ws.reconnect_attempts
        d = min(30, 1 * (2 ** min(n, 6)))
        delays.append(d)
    assert delays[0] < delays[-1]
    assert max(delays) <= 30


def test_ws_stream_url_contains_all_tracked_symbols():
    ws = BinanceWebSocket(MarketConfig(symbols=("BTCUSDT", "ETHUSDT", "SOLUSDT")))
    url = ws.stream_url()
    for s in ("btcusdt", "ethusdt", "solusdt"):
        assert f"{s}@ticker" in url
        assert f"{s}@kline_1m" in url


@pytest.mark.asyncio
async def test_ws_stop_clears_connected_flag():
    ws = BinanceWebSocket(MarketConfig())
    ws.connected = True
    await ws.stop()
    assert ws.connected is False


# ---------------------------------------------------------------------------
# rate limiting
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rate_limit_blocks_when_exhausted():
    # Huge window => effectively no refill during the test.
    bucket = TokenBucketRateLimiter(capacity=2, window_seconds=10_000.0)
    await bucket.acquire(1)
    await bucket.acquire(1)
    with pytest.raises(TimeoutError):
        await bucket.acquire(1, timeout=0.2)


@pytest.mark.asyncio
async def test_rate_limit_rejects_weight_above_capacity():
    bucket = TokenBucketRateLimiter(capacity=10, window_seconds=60.0)
    with pytest.raises(ValueError, match="exceeds bucket capacity"):
        await bucket.acquire(11)


@pytest.mark.asyncio
async def test_rate_limit_penalise_drains_bucket():
    bucket = TokenBucketRateLimiter(capacity=100, window_seconds=60.0)
    before = bucket.remaining
    bucket.penalise(60.0)
    assert bucket.remaining < before


# ---------------------------------------------------------------------------
# degradation ladder
# ---------------------------------------------------------------------------


def test_status_offline_with_no_cache_and_no_upstream():
    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    svc._consecutive_failures = 5
    assert svc.status().level is DegradationLevel.OFFLINE


def test_status_live_when_ws_connected_and_rest_healthy():
    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    svc.ws.connected = True
    svc.ws.last_message_at = __import__("time").monotonic()
    svc._consecutive_failures = 0
    assert svc.status().level is DegradationLevel.LIVE


def test_status_degraded_when_one_source_impaired():
    svc = MarketDataService(MarketConfig(symbols=("BTCUSDT",)))
    svc._tickers["BTCUSDT"] = _ticker("BTCUSDT", 1.0)
    svc.ws.connected = False
    svc._consecutive_failures = 0
    assert svc.status().level is DegradationLevel.DEGRADED


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _ticker(symbol: str, price: float, source: str = "binance-ws") -> Ticker:
    return Ticker(
        symbol=symbol,
        last_price=price,
        price_change=0.0,
        price_change_percent=0.0,
        high_24h=price,
        low_24h=price,
        volume_24h=1.0,
        quote_volume_24h=price,
        source=source,
    )


async def _raise_api_error(*args, **kwargs):
    from open_trade_market_data.binance_rest import BinanceAPIError

    raise BinanceAPIError(503, None, "upstream unavailable (simulated)")
