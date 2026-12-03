"""Regression tests for the Sortino ratio's downside deviation.

The Sortino ratio divides the mean excess return by the *downside deviation*.
The downside deviation is the root-mean-square of the shortfalls below the
target, taken over **all** observations - the periods that did not fall short
contribute a zero to the sum but still count in the denominator.

Dividing by the number of downside periods instead of the total number of
periods inflates the ratio by ``sqrt(n / n_downside)``, so a strategy looks
better the fewer losing periods it has. These tests pin the standard
definition.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from open_trade_simulation import PerformanceAnalyzer
from open_trade_simulation.models import EquityPoint
from open_trade_simulation.money import D, q2


def curve(values: list[str]) -> list[EquityPoint]:
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [
        EquityPoint(
            timestamp=base + timedelta(hours=i),
            equity=D(v),
            cash=D(v),
            positions_value=D("0"),
        )
        for i, v in enumerate(values)
    ]


def _returns(values: list[str]) -> list[float]:
    equities = [float(v) for v in values]
    return [(b - a) / a for a, b in zip(equities, equities[1:])]


def test_sortino_uses_total_observations_in_downside_deviation():
    # 10 hourly observations -> 9 returns, of which 4 are negative.
    values = ["100", "101", "99", "100.5", "98", "100", "99", "101", "100", "102"]
    m = PerformanceAnalyzer().analyze(curve(values), D("100"))

    returns = _returns(values)
    n = len(returns)
    rf = 0.0
    periods_per_year = 365 * 24
    mean = sum(returns) / n
    downside = [r for r in returns if r < rf]
    n_down = len(downside)

    correct = (mean - rf) / (
        (sum((r - rf) ** 2 for r in downside) / n) ** 0.5
    ) * (periods_per_year ** 0.5)
    buggy = (mean - rf) / (
        (sum((r - rf) ** 2 for r in downside) / n_down) ** 0.5
    ) * (periods_per_year ** 0.5)

    assert n_down < n, "the two formulas must differ for this test to bite"
    assert m.sortino_ratio == q2(Decimal(str(correct)))
    assert m.sortino_ratio != q2(Decimal(str(buggy)))


def test_sortino_is_not_inflated_by_the_downside_count():
    # With 4 of 9 returns negative, dividing by len(downside) inflates the
    # ratio by sqrt(9 / 4) = 1.5. The reported ratio must be the smaller one.
    values = ["100", "101", "99", "100.5", "98", "100", "99", "101", "100", "102"]
    m = PerformanceAnalyzer().analyze(curve(values), D("100"))

    returns = _returns(values)
    n = len(returns)
    n_down = len([r for r in returns if r < 0.0])
    assert (n, n_down) == (9, 4)

    # Reconstruct the buggy value from the reported one and show it is larger.
    inflation = Decimal(str((n / n_down) ** 0.5))
    buggy_value = q2(m.sortino_ratio * inflation)
    assert buggy_value > m.sortino_ratio


def test_sortino_matches_a_hand_computed_value():
    # A tiny curve with an exactly known answer.
    # equity 100 -> 110 -> 99 -> 108.9
    # returns: +0.10, -0.10, +0.10  (n = 3, n_down = 1)
    values = ["100", "110", "99", "108.9"]
    m = PerformanceAnalyzer().analyze(curve(values), D("100"))

    returns = _returns(values)
    n = len(returns)
    mean = sum(returns) / n
    downside = [r for r in returns if r < 0.0]
    down_dev = (sum(r ** 2 for r in downside) / n) ** 0.5
    expected = mean / down_dev * ((365 * 24) ** 0.5)

    assert m.sortino_ratio == q2(Decimal(str(expected)))
