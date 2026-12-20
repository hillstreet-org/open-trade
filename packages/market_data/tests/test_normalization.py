from datetime import datetime, timezone

import pytest

from open_trade_market_data.normalization import (
    interval_to_ms,
    normalize_depth,
    normalize_kline,
    normalize_ticker,
)

KLINE = [
    1704067200000, "42000.00", "42500.00", "41800.00", "42300.00", "1234.5",
    1704070799999, "52000000.0", 4321, "600.0", "25000000.0", "0",
]


def test_interval_to_ms():
    assert interval_to_ms("1m") == 60_000
    assert interval_to_ms("1h") == 3_600_000
    assert interval_to_ms("1d") == 86_400_000
    with pytest.raises(ValueError):
        interval_to_ms("7m")


def test_normalize_kline():
    candle = normalize_kline(KLINE, "btcusdt", "1h")
    assert candle.symbol == "BTCUSDT"
    assert candle.open == 42000.0
    assert candle.high == 42500.0
    assert candle.low == 41800.0
    assert candle.close == 42300.0
    assert candle.volume == 1234.5
    assert candle.trades == 4321
    assert candle.open_time.tzinfo is timezone.utc
    assert candle.is_closed is True


def test_in_progress_candle_is_not_closed():
    now = datetime(2024, 1, 1, 0, 30, tzinfo=timezone.utc)
    candle = normalize_kline(KLINE, "BTCUSDT", "1h", now=now)
    assert candle.is_closed is False


def test_malformed_kline_raises():
    with pytest.raises(ValueError):
        normalize_kline([1, 2, 3], "BTCUSDT", "1h")
    with pytest.raises(ValueError):
        normalize_kline([0, "abc", 1, 1, 1, 1, 1, 1, 1], "BTCUSDT", "1h")


def test_normalize_ticker():
    ticker = normalize_ticker(
        {
            "symbol": "ETHUSDT",
            "lastPrice": "2300.5",
            "priceChange": "-20.5",
            "priceChangePercent": "-0.88",
            "highPrice": "2400",
            "lowPrice": "2250",
            "volume": "100000",
            "quoteVolume": "230000000",
        }
    )
    assert ticker.symbol == "ETHUSDT"
    assert ticker.last_price == 2300.5
    assert ticker.price_change_percent == -0.88


def test_normalize_depth_and_spread():
    book = normalize_depth(
        {"bids": [["100.0", "2.0"]], "asks": [["100.1", "1.5"]]}, "BTCUSDT"
    )
    assert book.best_bid == 100.0
    assert book.best_ask == 100.1
    assert book.mid_price == pytest.approx(100.05)
    assert book.spread_bps == pytest.approx(9.995, rel=1e-3)


def test_crossed_book_rejected():
    with pytest.raises(ValueError):
        normalize_depth({"bids": [["101", "1"]], "asks": [["100", "1"]]}, "BTCUSDT")
