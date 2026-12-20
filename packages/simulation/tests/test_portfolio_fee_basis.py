"""Regression tests: realized P&L must reconcile with the actual equity change.

`Portfolio.apply_buy` booked the fill price as the position's cost basis and
never folded the buy commission into it. `apply_sell` then computed

    pnl = (sell_price - average_cost) * qty - sell_fee

which omits the buy fee entirely. So `realized_pnl` overstated the true
profit by exactly the buy commission, and `unrealized_pnl` (which also reads
`average_cost`) was overstated by the same amount while the position was open.

The invariant that must hold for a round trip is:

    equity_after - initial_capital == realized_pnl

These tests pin that invariant. They fail on the pre-fix code.
"""

from decimal import Decimal as D

from open_trade_simulation.engine import SimulationEngine
from open_trade_simulation.fees import FeeModel, SlippageModel
from open_trade_simulation.models import Side
from open_trade_simulation.portfolio import Portfolio


def _engine(fee_bps: str, slip_bps: str = "0") -> SimulationEngine:
    eng = SimulationEngine(initial_capital=D("1000"))
    eng.fee_model = FeeModel(taker_bps=D(fee_bps), maker_bps=D("0"))
    eng.slippage_model = SlippageModel(base_bps=D(slip_bps), impact_coefficient=D("0"))
    return eng


def test_round_trip_realized_pnl_reconciles_with_equity():
    """Buy 1 @ 100, sell 1 @ 110, 10 bps per side. True profit is 9.79, not 9.90."""
    eng = _engine("10")
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity=D("1"), reference_price=D("100"))
    eng.submit_order(symbol="BTCUSDT", side=Side.SELL, quantity=D("1"), reference_price=D("110"))

    snap = eng.portfolio.snapshot({"BTCUSDT": D("110")})
    equity_change = snap.equity - D("1000")

    # 10 USDT gross gain, minus 0.10 buy fee, minus 0.11 sell fee.
    assert equity_change == D("9.79")
    assert snap.realized_pnl == equity_change, (
        f"realized_pnl {snap.realized_pnl} does not reconcile with equity change {equity_change}"
    )


def test_buy_fee_is_in_the_cost_basis():
    """average_cost must include the commission paid to acquire the units."""
    p = Portfolio(cash=D("10000"), initial_capital=D("10000"))
    p.apply_buy("BTCUSDT", D("1"), D("100"), D("0.10"))
    # 100 notional + 0.10 fee over 1 unit.
    assert p.position("BTCUSDT").average_cost == D("100.10")


def test_unrealized_pnl_is_net_of_buy_fee():
    """While the position is open, unrealized P&L must not ignore the buy fee."""
    eng = _engine("10")
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity=D("1"), reference_price=D("100"))

    snap = eng.portfolio.snapshot({"BTCUSDT": D("110")})
    # Marked at 110: 10 gross gain less the 0.10 buy fee.
    assert snap.unrealized_pnl == D("9.90")
    # And equity must agree with cash + marked position value.
    assert snap.equity == snap.cash + snap.positions_value


def test_zero_fee_round_trip_is_unchanged():
    """With no fees the cost basis is the raw price and P&L is the gross gain."""
    eng = _engine("0")
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity=D("1"), reference_price=D("100"))
    eng.submit_order(symbol="BTCUSDT", side=Side.SELL, quantity=D("1"), reference_price=D("110"))

    snap = eng.portfolio.snapshot({"BTCUSDT": D("110")})
    assert snap.realized_pnl == D("10.00")
    assert snap.equity - D("1000") == D("10.00")


def test_weighted_average_cost_with_fees():
    """Two buys at different prices, each with a fee, average correctly."""
    p = Portfolio(cash=D("10000"), initial_capital=D("10000"))
    p.apply_buy("BTCUSDT", D("0.1"), D("100"), D("0.05"))
    p.apply_buy("BTCUSDT", D("0.1"), D("200"), D("0.10"))
    # (10.05 + 20.10) / 0.2 = 150.75
    assert p.position("BTCUSDT").average_cost == D("150.75")
    assert p.position("BTCUSDT").quantity == D("0.2")
