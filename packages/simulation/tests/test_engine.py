from decimal import Decimal

import pytest

from open_trade_simulation import (
    FeeModel,
    InsufficientFunds,
    Portfolio,
    Side,
    SimulationEngine,
    SlippageModel,
)
from open_trade_simulation.money import D


def engine(capital: str = "1000") -> SimulationEngine:
    return SimulationEngine(initial_capital=D(capital))


def test_initial_capital_creates_deposit_entry():
    e = engine("500")
    assert e.portfolio.cash == D("500")
    assert len(e.ledger) == 1
    assert e.ledger.balance == D("500")


def test_market_buy_fills_and_debits_cash():
    e = engine("1000")
    order = e.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.01", reference_price="40000")
    assert order.status.value == "filled"
    assert order.filled_quantity == D("0.01")
    # 0.01 * 40000 = 400 notional, plus slippage and fee
    assert e.portfolio.cash < D("600")
    assert e.portfolio.position("BTCUSDT").quantity == D("0.01")
    assert len(e.fills) == 1


def test_buy_then_sell_books_realized_pnl():
    e = engine("1000")
    e.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.01", reference_price="40000")
    e.submit_order(symbol="BTCUSDT", side=Side.SELL, quantity="0.01", reference_price="45000")
    assert e.portfolio.position("BTCUSDT").quantity == D("0")
    assert e.portfolio.realized_pnl > D("0")
    assert len(e.trades) == 1
    assert e.trades[0].realized_pnl > D("0")


def test_insufficient_funds_rejects_order():
    e = engine("10")
    order = e.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="1", reference_price="40000")
    assert order.status.value == "rejected"
    assert "insufficient" in (order.reject_reason or "")
    assert e.portfolio.cash == D("10")


def test_sell_without_position_rejected():
    e = engine("1000")
    order = e.submit_order(symbol="ETHUSDT", side=Side.SELL, quantity="1", reference_price="2000")
    assert order.status.value == "rejected"


def test_idempotent_client_order_id():
    e = engine("1000")
    a = e.submit_order(
        symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="40000",
        client_order_id="abc-123",
    )
    b = e.submit_order(
        symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="40000",
        client_order_id="abc-123",
    )
    assert a.id == b.id
    assert len(e.fills) == 1


def test_limit_order_rests_when_not_crossed():
    e = engine("1000")
    order = e.submit_order(
        symbol="BTCUSDT", side=Side.BUY, quantity="0.001",
        order_type="limit", limit_price="30000", reference_price="40000",
    )
    assert order.status.value == "pending"
    assert len(e.fills) == 0


def test_limit_order_fills_when_crossed():
    e = engine("1000")
    order = e.submit_order(
        symbol="BTCUSDT", side=Side.BUY, quantity="0.001",
        order_type="limit", limit_price="41000", reference_price="40000",
    )
    assert order.status.value == "filled"


def test_slippage_moves_price_against_trader():
    e = engine("1000")
    buy = e.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="40000")
    assert buy.average_fill_price > D("40000")
    e2 = engine("1000")
    e2.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.01", reference_price="40000")
    sell = e2.submit_order(symbol="BTCUSDT", side=Side.SELL, quantity="0.01", reference_price="40000")
    assert sell.average_fill_price < D("40000")


def test_slippage_scales_with_depth():
    model = SlippageModel()
    small = model.slippage_bps(D("100"), D("100000"))
    large = model.slippage_bps(D("50000"), D("100000"))
    assert large > small


def test_fee_model_bps():
    model = FeeModel(taker_bps=D("10"))
    assert model.fee_for(D("1000")) == D("1.00")
    assert model.fee_for(D("1000"), maker=True) == D("0.00")


def test_cost_preview_does_not_mutate():
    e = engine("1000")
    before = e.portfolio.cash
    preview = e.cost_preview(symbol="BTCUSDT", side="buy", quantity="0.01", reference_price="40000")
    assert e.portfolio.cash == before
    assert preview.fee > D("0")
    assert preview.fill_price > preview.reference_price


def test_portfolio_weighted_average_cost():
    p = Portfolio(cash=D("10000"), initial_capital=D("10000"))
    p.apply_buy("BTCUSDT", D("0.1"), D("100"), D("0"))
    p.apply_buy("BTCUSDT", D("0.1"), D("200"), D("0"))
    assert p.position("BTCUSDT").average_cost == D("150.00")
    assert p.position("BTCUSDT").quantity == D("0.2")


def test_snapshot_equity_reconciles():
    e = engine("1000")
    e.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.01", reference_price="40000")
    snap = e.snapshot({"BTCUSDT": D("40000")})
    assert snap.equity == snap.cash + snap.positions_value
    assert snap.equity < D("1000")  # fees + slippage cost


def test_ledger_balance_matches_cash():
    e = engine("1000")
    e.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.01", reference_price="40000")
    e.submit_order(symbol="BTCUSDT", side=Side.SELL, quantity="0.01", reference_price="42000")
    assert e.ledger.balance == e.portfolio.cash


def test_reset_clears_state():
    e = engine("1000")
    e.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.01", reference_price="40000")
    e.reset("500")
    assert e.portfolio.cash == D("500")
    assert len(e.orders) == 0
    assert len(e.fills) == 0
