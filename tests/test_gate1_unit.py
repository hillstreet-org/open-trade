"""GATE 1 - Unit tests: money, fees, FX, portfolio accounting, ledger.

These target the invariants the whole product rests on: Decimal-only money,
pessimistic fees, FX with provenance, weighted-average cost, and a ledger that
reconciles to cash.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from open_trade_simulation import (
    FeeModel,
    Ledger,
    Portfolio,
    Side,
    SimulationEngine,
    SlippageModel,
)
from open_trade_simulation.fx import FXConverter, FXRate, StaticFXProvider
from open_trade_simulation.money import D, q2, q8
from open_trade_simulation.models import LedgerEntryType, Position


# ---------------------------------------------------------------------------
# money
# ---------------------------------------------------------------------------


def test_float_never_enters_money_path():
    """A float must be coerced via repr, not binary expansion."""
    assert D(0.1) == Decimal("0.1")
    assert D(0.1) + D(0.2) == Decimal("0.3")
    # The classic float trap: 0.1 + 0.2 != 0.3 in binary.
    assert D(0.1) + D(0.2) != Decimal(0.1) + Decimal(0.2)


def test_q2_rounds_half_up():
    assert q2("1.005") == Decimal("1.01")
    assert q2("1.004") == Decimal("1.00")
    assert q2("-1.005") == Decimal("-1.01")


def test_q8_rounds_down_never_overcredits():
    """Quantity must never round UP - that would mint asset out of nothing."""
    assert q8("0.000000019") == Decimal("0.00000001")
    assert q8("0.000000011") == Decimal("0.00000001")
    assert q8("1.999999999") == Decimal("1.99999999")


# ---------------------------------------------------------------------------
# fees
# ---------------------------------------------------------------------------


def test_taker_fee_is_ten_bps():
    m = FeeModel()
    assert m.fee_for(Decimal("1000")) == Decimal("1.00")


def test_maker_fee_is_zero_by_default():
    m = FeeModel()
    assert m.fee_for(Decimal("1000"), maker=True) == Decimal("0.00")


def test_minimum_fee_floor_applies():
    m = FeeModel(minimum_fee=Decimal("0.10"))
    # 1 USDT notional at 10bps = 0.001, floored to 0.10
    assert m.fee_for(Decimal("1")) == Decimal("0.10")


def test_fee_is_never_negative():
    m = FeeModel()
    assert m.fee_for(Decimal("0")) == Decimal("0.00")


def test_slippage_always_against_trader():
    s = SlippageModel()
    buy_fill, _, _ = s.apply(Decimal("100"), Side.BUY, Decimal("1"))
    sell_fill, _, _ = s.apply(Decimal("100"), Side.SELL, Decimal("1"))
    assert buy_fill > Decimal("100")
    assert sell_fill < Decimal("100")


def test_slippage_capped_at_max_bps():
    s = SlippageModel(base_bps=Decimal("2"), impact_coefficient=Decimal("15"), max_bps=Decimal("150"))
    # Enormous order vs tiny depth -> would be thousands of bps, capped at 150
    bps = s.slippage_bps(Decimal("1000000"), Decimal("1"))
    assert bps == Decimal("150")


def test_slippage_without_depth_uses_base_only():
    s = SlippageModel()
    assert s.slippage_bps(Decimal("1000"), None) == Decimal("2")


# ---------------------------------------------------------------------------
# FX
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fx_rate_carries_timestamp_and_is_not_live():
    conv = FXConverter(StaticFXProvider(php_per_usdt=Decimal("58.50")))
    rate = await conv.rate()
    assert rate.php_per_usdt == Decimal("58.50")
    assert rate.observed_at.tzinfo is not None
    assert rate.is_live is False


@pytest.mark.asyncio
async def test_php_to_usdt_500_pesos():
    conv = FXConverter(StaticFXProvider(php_per_usdt=Decimal("58.50")))
    quote = await conv.php_to_usdt(Decimal("500"))
    assert quote.amount == Decimal("8.55")
    assert quote.from_currency == "PHP"
    assert quote.to_currency == "USDT"
    assert quote.rate.php_per_usdt == Decimal("58.50")


@pytest.mark.asyncio
async def test_usdt_to_php_roundtrip_is_stable():
    conv = FXConverter(StaticFXProvider(php_per_usdt=Decimal("58.50")))
    usdt = await conv.php_to_usdt(Decimal("500"))
    back = await conv.usdt_to_php(usdt.amount)
    # 8.55 * 58.50 = 500.175 -> quantized to 500.18 (rounding at the boundary)
    assert back.amount == Decimal("500.18")


@pytest.mark.asyncio
async def test_fx_zero_rate_raises_not_divides_by_zero():
    class ZeroProvider:
        async def get_rate(self):
            return FXRate(
                php_per_usdt=Decimal("0"),
                observed_at=datetime.now(timezone.utc),
                source="broken",
            )

    conv = FXConverter(ZeroProvider())
    with pytest.raises(ValueError, match="invalid FX rate"):
        await conv.php_to_usdt(Decimal("500"))


@pytest.mark.asyncio
async def test_fx_provider_failure_falls_back_and_labels_itself():
    class Boom:
        async def get_rate(self):
            raise RuntimeError("provider down")

    conv = FXConverter(Boom())
    rate = await conv.rate()
    assert rate.source == "fallback-constant"
    assert rate.is_live is False
    assert "unavailable" in rate.note.lower()


@pytest.mark.asyncio
async def test_fx_rate_is_cached_within_max_age():
    calls = {"n": 0}

    class Counting:
        async def get_rate(self):
            calls["n"] += 1
            return FXRate(
                php_per_usdt=Decimal("58.50"),
                observed_at=datetime.now(timezone.utc),
                source="counting",
            )

    conv = FXConverter(Counting(), max_age_seconds=300)
    await conv.rate()
    await conv.rate()
    await conv.rate()
    assert calls["n"] == 1


# ---------------------------------------------------------------------------
# portfolio accounting
# ---------------------------------------------------------------------------


def test_weighted_average_cost_across_two_buys():
    p = Portfolio(cash=Decimal("20000"), initial_capital=Decimal("20000"))
    p.apply_buy("BTCUSDT", Decimal("0.1"), Decimal("60000"), Decimal("6"))
    p.apply_buy("BTCUSDT", Decimal("0.1"), Decimal("64000"), Decimal("6.4"))
    pos = p.positions["BTCUSDT"]
    assert pos.quantity == Decimal("0.2")
    # Include both entry fees in the weighted cost basis.
    assert pos.average_cost == Decimal("62062.00")


def test_sell_books_realized_pnl_net_of_fee():
    p = Portfolio(cash=Decimal("10000"), initial_capital=Decimal("10000"))
    p.apply_buy("BTCUSDT", Decimal("0.1"), Decimal("60000"), Decimal("6"))
    net, pnl = p.apply_sell("BTCUSDT", Decimal("0.1"), Decimal("66000"), Decimal("6.6"))
    # Net proceeds are 6593.40 and the entry cost including its fee is 6006.00.
    assert net == Decimal("6593.40")
    assert pnl == Decimal("587.40")
    assert p.realized_pnl == Decimal("587.40")


def test_sell_more_than_held_raises():
    p = Portfolio(cash=Decimal("10000"), initial_capital=Decimal("10000"))
    p.apply_buy("BTCUSDT", Decimal("0.1"), Decimal("60000"), Decimal("6"))
    with pytest.raises(ValueError, match="insufficient position"):
        p.apply_sell("BTCUSDT", Decimal("0.2"), Decimal("60000"), Decimal("6"))


def test_buy_beyond_cash_raises():
    p = Portfolio(cash=Decimal("100"), initial_capital=Decimal("100"))
    with pytest.raises(ValueError, match="insufficient cash"):
        p.apply_buy("BTCUSDT", Decimal("1"), Decimal("60000"), Decimal("6"))


def test_closing_position_zeroes_average_cost():
    p = Portfolio(cash=Decimal("10000"), initial_capital=Decimal("10000"))
    p.apply_buy("BTCUSDT", Decimal("0.1"), Decimal("60000"), Decimal("6"))
    p.apply_sell("BTCUSDT", Decimal("0.1"), Decimal("60000"), Decimal("6"))
    pos = p.positions["BTCUSDT"]
    assert pos.quantity == Decimal("0")
    assert pos.average_cost == Decimal("0")
    assert pos.opened_at is None


def test_unrealized_pnl_uses_mark_price():
    p = Portfolio(cash=Decimal("10000"), initial_capital=Decimal("10000"))
    p.apply_buy("BTCUSDT", Decimal("0.1"), Decimal("60000"), Decimal("6"))
    assert p.unrealized_pnl({"BTCUSDT": Decimal("70000")}) == Decimal("994.00")


def test_equity_reconciles_cash_plus_positions():
    p = Portfolio(cash=Decimal("10000"), initial_capital=Decimal("10000"))
    p.apply_buy("BTCUSDT", Decimal("0.1"), Decimal("60000"), Decimal("6"))
    snap = p.snapshot({"BTCUSDT": Decimal("65000")})
    assert snap.equity == q2(snap.cash + snap.positions_value)
    assert snap.cash == Decimal("3994.00")


# ---------------------------------------------------------------------------
# ledger
# ---------------------------------------------------------------------------


def test_ledger_running_balance_matches_cash():
    eng = SimulationEngine(initial_capital=Decimal("500"))
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="60000")
    assert eng.ledger.entries[-1].balance_after == eng.portfolio.cash


def test_ledger_is_append_only_and_sequenced():
    eng = SimulationEngine(initial_capital=Decimal("500"))
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="60000")
    seqs = [e.seq for e in eng.ledger.entries]
    assert seqs == sorted(seqs)
    assert len(seqs) == len(set(seqs))


def test_genesis_deposit_is_recorded():
    eng = SimulationEngine(initial_capital=Decimal("500"))
    assert eng.ledger.entries[0].entry_type is LedgerEntryType.DEPOSIT
    assert eng.ledger.entries[0].amount == Decimal("500.00")


def test_ledger_balance_never_negative_after_buy():
    eng = SimulationEngine(initial_capital=Decimal("500"))
    eng.submit_order(symbol="BTCUSDT", side=Side.BUY, quantity="0.001", reference_price="60000")
    assert all(e.balance_after >= 0 for e in eng.ledger.entries)
