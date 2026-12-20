from decimal import Decimal

from open_trade_simulation import PerformanceAnalyzer
from open_trade_simulation.models import EquityPoint
from open_trade_simulation.money import D


def curve(values: list[str]) -> list[EquityPoint]:
    from datetime import datetime, timedelta, timezone

    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [
        EquityPoint(timestamp=base + timedelta(hours=i), equity=D(v), cash=D(v), positions_value=D("0"))
        for i, v in enumerate(values)
    ]


def test_total_return():
    m = PerformanceAnalyzer().analyze(curve(["100", "110"]), D("100"))
    assert m.total_return_pct == D("10.00")


def test_max_drawdown():
    m = PerformanceAnalyzer().analyze(curve(["100", "120", "90", "110"]), D("100"))
    assert m.max_drawdown_pct == D("25.00")
    assert m.max_drawdown_abs == D("30.00")


def test_win_rate_and_profit_factor():
    trades = [
        {"realized_pnl": "10"},
        {"realized_pnl": "-5"},
        {"realized_pnl": "20"},
        {"realized_pnl": "-5"},
    ]
    m = PerformanceAnalyzer().analyze(curve(["100", "120"]), D("100"), trades)
    assert m.total_trades == 4
    assert m.winning_trades == 2
    assert m.win_rate_pct == D("50.00")
    assert m.profit_factor == D("3.00")


def test_empty_curve_is_safe():
    m = PerformanceAnalyzer().analyze([], D("100"))
    assert m.total_return_pct == D("0")
    assert "no equity observations" in m.notes


def test_flat_curve_has_zero_volatility():
    m = PerformanceAnalyzer().analyze(curve(["100"] * 10), D("100"))
    assert m.volatility_pct == D("0.00")
    assert m.max_drawdown_pct == D("0.00")
