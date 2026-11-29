"""Regression: the pre-trade gate must not block a risk-reducing SELL.

Before the fix, ``pre_trade_check`` applied the concentration and
position-count limits to the *gross order size*, so a sell that closed or
trimmed a position was refused for being "too large". A position that had
grown past the cap could never be sold down, and at the open-position limit a
sell that would free a slot was refused.

These tests pin the corrected behaviour and, just as importantly, pin that a
BUY is still gated exactly as before.
"""

from __future__ import annotations

from decimal import Decimal

from app.services.risk import RiskEngine


def _engine(**kw) -> RiskEngine:
    params = {
        "max_position_pct": Decimal("5"),
        "max_daily_loss_pct": Decimal("2"),
        "max_drawdown_pct": Decimal("10"),
        "max_open_positions": 3,
    }
    params.update(kw)
    return RiskEngine(**params)


def test_sell_that_closes_a_position_is_allowed_at_the_position_limit():
    """At the open-position limit, a sell that frees a slot must pass."""
    r = _engine().pre_trade_check(
        equity=Decimal("1000"),
        order_notional=Decimal("100"),
        open_positions=3,
        side="sell",
        current_position_notional=Decimal("100"),
    )
    assert r.passed, r.message


def test_sell_that_trims_an_over_cap_position_is_allowed():
    """A position at 6% of equity (over the 5% cap) must be sellable down."""
    r = _engine().pre_trade_check(
        equity=Decimal("1000"),
        order_notional=Decimal("60"),
        open_positions=1,
        side="sell",
        current_position_notional=Decimal("60"),
    )
    assert r.passed, r.message


def test_sell_that_leaves_the_position_over_the_cap_is_refused():
    """A partial sell that still leaves the position over the cap is refused."""
    r = _engine().pre_trade_check(
        equity=Decimal("1000"),
        order_notional=Decimal("10"),
        open_positions=1,
        side="sell",
        current_position_notional=Decimal("100"),
    )
    assert not r.passed
    assert r.rule == "pre_trade_concentration"


def test_buy_over_the_cap_is_still_refused():
    """The fix must not weaken the gate for a risk-increasing buy."""
    r = _engine().pre_trade_check(
        equity=Decimal("1000"),
        order_notional=Decimal("60"),
        open_positions=1,
        side="buy",
        current_position_notional=Decimal("0"),
    )
    assert not r.passed
    assert r.rule == "pre_trade_concentration"


def test_buy_at_the_position_limit_is_still_refused():
    r = _engine().pre_trade_check(
        equity=Decimal("1000"),
        order_notional=Decimal("10"),
        open_positions=3,
        side="buy",
        current_position_notional=Decimal("0"),
    )
    assert not r.passed
    assert r.rule == "pre_trade_position_count"


def test_unknown_side_keeps_the_old_gross_behaviour():
    """Callers that do not pass a side are gated exactly as before."""
    r = _engine().pre_trade_check(
        equity=Decimal("1000"), order_notional=Decimal("60"), open_positions=0
    )
    assert not r.passed
    assert r.rule == "pre_trade_concentration"
