"""Regression: the equity point at bar i must not contain a fill from bar i+1."""

from decimal import Decimal

from open_trade_simulation import BacktestConfig, Backtester, buy_and_hold
from open_trade_simulation.money import D


class FakeCandle:
    def __init__(self, i: int, price: float):
        from datetime import datetime, timedelta, timezone

        self.open_time = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=i)
        self.open = price
        self.high = price * 1.01
        self.low = price * 0.99
        self.close = price
        self.volume = 100.0


def trending_series(n: int = 20, start: float = 100.0, step: float = 1.0):
    return [FakeCandle(i, start + i * step) for i in range(n)]


def test_first_equity_point_is_untouched_initial_capital():
    """At bar 0 no order can have filled yet: the signal is only decided on
    bar 0's close and executes at bar 1's open. So the bar-0 point must be
    exactly the initial capital, with no position value."""
    candles = trending_series()
    cfg = BacktestConfig(symbol="BTCUSDT", initial_capital=D("1000"), warmup_bars=0)
    result = Backtester(cfg).run(candles, buy_and_hold())

    first = result.equity_curve[0]
    assert first.cash == cfg.initial_capital, (
        f"bar-0 cash {first.cash} != initial capital {cfg.initial_capital}: "
        "a fill from bar 1's open leaked into the bar-0 point"
    )
    assert first.positions_value == D("0"), (
        f"bar-0 positions_value {first.positions_value} != 0: "
        "a position bought at bar 1's open is already in the bar-0 point"
    )
    assert first.equity == cfg.initial_capital


def test_equity_point_never_reflects_a_future_fill():
    """Every point's cash must equal the cash after the fills that happened at
    or before that bar - i.e. the point recorded at bar i must equal the
    snapshot taken at bar i's close, before bar i+1's open fill."""
    candles = trending_series()
    cfg = BacktestConfig(symbol="BTCUSDT", initial_capital=D("1000"), warmup_bars=0)
    result = Backtester(cfg).run(candles, buy_and_hold())

    # buy_and_hold buys once at bar 1's open. So bar 0 is pre-trade and every
    # later bar is post-trade. If bar 0 shows a position, the curve is shifted.
    assert result.equity_curve[0].positions_value == D("0")
    assert result.equity_curve[1].positions_value > D("0")
