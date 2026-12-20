from decimal import Decimal

from open_trade_simulation import BacktestConfig, Backtester, buy_and_hold, sma_crossover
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


def trending_series(n: int = 200, start: float = 100.0, step: float = 0.5):
    return [FakeCandle(i, start + i * step) for i in range(n)]


def test_backtest_is_deterministic():
    candles = trending_series()
    cfg = BacktestConfig(symbol="BTCUSDT", initial_capital=D("1000"))
    a = Backtester(cfg).run(candles, sma_crossover(5, 20))
    b = Backtester(cfg).run(candles, sma_crossover(5, 20))
    assert a.to_dict() == b.to_dict()


def test_buy_and_hold_profits_in_uptrend():
    candles = trending_series()
    cfg = BacktestConfig(symbol="BTCUSDT", initial_capital=D("1000"))
    result = Backtester(cfg).run(candles, buy_and_hold())
    assert result.final_equity > D("1000")
    assert result.metrics.total_return_pct > D("0")
    assert result.bars_processed == len(candles)


def test_backtest_equity_curve_length_matches_bars():
    candles = trending_series(100)
    cfg = BacktestConfig(symbol="BTCUSDT", initial_capital=D("1000"))
    result = Backtester(cfg).run(candles, sma_crossover(5, 20))
    assert len(result.equity_curve) == 100


def test_empty_series_returns_zero_metrics():
    cfg = BacktestConfig(symbol="BTCUSDT", initial_capital=D("1000"))
    result = Backtester(cfg).run([], buy_and_hold())
    assert result.bars_processed == 0
    assert result.final_equity == D("1000")


def test_no_lookahead_strategy_sees_only_past():
    """A strategy that records history length must never see more than i+1 bars."""
    seen: list[int] = []

    def spy(history, position_qty):
        seen.append(len(history))
        from open_trade_simulation.backtest import Signal

        return Signal(D("0"), "spy")

    candles = trending_series(50)
    cfg = BacktestConfig(symbol="BTCUSDT", initial_capital=D("1000"), warmup_bars=5)
    Backtester(cfg).run(candles, spy)
    assert seen == list(range(6, 51))
