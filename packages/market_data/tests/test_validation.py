from datetime import datetime, timedelta, timezone

from open_trade_market_data.models import Candle
from open_trade_market_data.validation import validate_candles

BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def make_series(n: int = 100, step_minutes: int = 60, skip: set[int] | None = None) -> list[Candle]:
    skip = skip or set()
    out: list[Candle] = []
    price = 100.0
    for i in range(n):
        if i in skip:
            continue
        open_time = BASE + timedelta(minutes=step_minutes * i)
        price *= 1.001
        out.append(
            Candle(
                symbol="BTCUSDT",
                interval="1h",
                open_time=open_time,
                close_time=open_time + timedelta(minutes=step_minutes) - timedelta(milliseconds=1),
                open=price,
                high=price * 1.002,
                low=price * 0.998,
                close=price * 1.001,
                volume=10.0,
                quote_volume=1000.0,
                trades=5,
            )
        )
    return out


def test_clean_series_passes():
    report = validate_candles(make_series())
    assert report.passed
    assert report.score > 0.99
    assert report.gap_count == 0
    assert report.invalid_ohlc_count == 0


def test_empty_series_fails():
    report = validate_candles([])
    assert not report.passed
    assert report.score == 0.0
    assert "empty series" in report.issues


def test_gaps_are_detected_and_penalised():
    report = validate_candles(make_series(100, skip={10, 11, 12, 40, 41}))
    assert report.gap_count == 5
    assert report.score < 1.0
    assert any("missing candles" in i for i in report.issues)


def test_invalid_ohlc_is_rejected():
    series = make_series(50)
    series[5].high = series[5].low * 0.5  # high below low
    report = validate_candles(series)
    assert report.invalid_ohlc_count >= 1
    assert not report.passed


def test_duplicates_are_counted():
    series = make_series(50)
    series.append(series[10])
    report = validate_candles(series)
    assert report.duplicate_count == 1


def test_negative_volume_is_rejected():
    series = make_series(50)
    series[3].volume = -1.0
    report = validate_candles(series)
    assert report.negative_volume_count == 1
    assert not report.passed
