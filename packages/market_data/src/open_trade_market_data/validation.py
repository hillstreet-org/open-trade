"""Data-quality validation for candle series.

A backtest is only as honest as its inputs. This module is the gate: it scores
a series 0..1 and refuses to let a low-quality series be used for anything but
display. Checks are deliberately conservative and explain themselves in
``issues`` so the dashboard can show *why* a feed is degraded.
"""

from __future__ import annotations

import statistics
from typing import Sequence

from .models import Candle, DataQualityReport
from .normalization import interval_to_ms


def validate_candles(
    candles: Sequence[Candle],
    *,
    max_gap_ratio: float = 0.02,
    outlier_zscore: float = 8.0,
    min_score: float = 0.9,
) -> DataQualityReport:
    """Validate an ordered candle series and return a scored report."""
    symbol = candles[0].symbol if candles else "UNKNOWN"
    interval = candles[0].interval if candles else "1m"
    issues: list[str] = []

    if not candles:
        return DataQualityReport(
            symbol=symbol,
            interval=interval,
            candle_count=0,
            expected_count=0,
            gap_count=0,
            duplicate_count=0,
            invalid_ohlc_count=0,
            negative_volume_count=0,
            outlier_count=0,
            score=0.0,
            passed=False,
            issues=["empty series"],
        )

    step = interval_to_ms(interval)
    ordered = sorted(candles, key=lambda c: c.open_time)

    # --- duplicates -------------------------------------------------------
    seen: set[int] = set()
    duplicate_count = 0
    for c in ordered:
        key = int(c.open_time.timestamp() * 1000)
        if key in seen:
            duplicate_count += 1
        seen.add(key)
    if duplicate_count:
        issues.append(f"{duplicate_count} duplicate open_time values")

    # --- gaps -------------------------------------------------------------
    gap_count = 0
    for prev, cur in zip(ordered, ordered[1:]):
        delta = int((cur.open_time - prev.open_time).total_seconds() * 1000)
        if delta > step:
            gap_count += max(0, round(delta / step) - 1)
    expected_count = len(ordered) + gap_count
    gap_ratio = gap_count / expected_count if expected_count else 0.0
    if gap_ratio > max_gap_ratio:
        issues.append(f"{gap_count} missing candles ({gap_ratio:.1%} of series)")

    # --- OHLC integrity ---------------------------------------------------
    invalid_ohlc = 0
    negative_volume = 0
    for c in ordered:
        if c.high < max(c.open, c.close) or c.low > min(c.open, c.close) or c.high < c.low:
            invalid_ohlc += 1
        if c.volume < 0 or c.quote_volume < 0:
            negative_volume += 1
        if min(c.open, c.high, c.low, c.close) <= 0:
            invalid_ohlc += 1
    if invalid_ohlc:
        issues.append(f"{invalid_ohlc} candles violate OHLC invariants")
    if negative_volume:
        issues.append(f"{negative_volume} candles have negative volume")

    # --- return outliers --------------------------------------------------
    outlier_count = 0
    returns = [
        (cur.close - prev.close) / prev.close
        for prev, cur in zip(ordered, ordered[1:])
        if prev.close > 0
    ]
    if len(returns) >= 20:
        mean = statistics.fmean(returns)
        stdev = statistics.pstdev(returns)
        if stdev > 0:
            outlier_count = sum(1 for r in returns if abs((r - mean) / stdev) > outlier_zscore)
            if outlier_count:
                issues.append(f"{outlier_count} return outliers beyond {outlier_zscore}σ")

    # --- score ------------------------------------------------------------
    # Weighted penalty model: gaps hurt most (they corrupt backtests), then
    # structural invalidity, then statistical anomalies.
    penalty = (
        min(1.0, gap_ratio / max_gap_ratio) * 0.45
        + min(1.0, invalid_ohlc / max(1, len(ordered)) * 20) * 0.30
        + min(1.0, duplicate_count / max(1, len(ordered)) * 20) * 0.15
        + min(1.0, outlier_count / max(1, len(returns)) * 20) * 0.10
    )
    score = max(0.0, 1.0 - penalty)
    passed = score >= min_score and invalid_ohlc == 0 and negative_volume == 0

    return DataQualityReport(
        symbol=symbol,
        interval=interval,
        candle_count=len(ordered),
        expected_count=expected_count,
        gap_count=gap_count,
        duplicate_count=duplicate_count,
        invalid_ohlc_count=invalid_ohlc,
        negative_volume_count=negative_volume,
        outlier_count=outlier_count,
        score=score,
        passed=passed,
        issues=issues,
    )
