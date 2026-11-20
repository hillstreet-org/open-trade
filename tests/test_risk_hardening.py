"""Risk layer: the four controls that stop a runaway.

The product asks for position caps, a daily loss limit, a kill switch and a
denylist. All four already exist; these tests pin the behaviour so a future
change cannot quietly weaken one of them.

They are written as *adversarial* tests: each one tries to get past a control
and asserts that it cannot. A test that only checks a limit is configured would
pass even if the limit were never enforced.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.risk import RiskEngine
from app.services.tool_contracts import (
    ALLOWED_EFFECTS,
    LIVE_TRADING_DENYLIST,
    DenylistViolation,
    find_denylisted_term,
    validate_tool_call,
)


# ---------------------------------------------------------------------------
# 1. position caps
# ---------------------------------------------------------------------------


def _engine(**kw) -> RiskEngine:
    params = {
        "max_position_pct": Decimal("5"),
        "max_daily_loss_pct": Decimal("2"),
        "max_drawdown_pct": Decimal("10"),
        "max_open_positions": 3,
    }
    params.update(kw)
    return RiskEngine.from_params(params)


def test_order_above_position_cap_is_refused():
    r = _engine().pre_trade_check(
        equity=Decimal("1000"), order_notional=Decimal("60"), open_positions=0
    )
    assert not r.passed
    assert r.rule == "pre_trade_concentration"


def test_order_exactly_at_the_cap_is_allowed():
    r = _engine().pre_trade_check(
        equity=Decimal("1000"), order_notional=Decimal("50"), open_positions=0
    )
    assert r.passed


def test_order_just_above_the_cap_is_refused():
    """The boundary is inclusive: 5.01% must fail where 5.00% passes."""
    r = _engine().pre_trade_check(
        equity=Decimal("1000"), order_notional=Decimal("50.01"), open_positions=0
    )
    assert not r.passed


def test_position_cap_scales_with_equity():
    """A cap is a percentage, not an absolute amount."""
    engine = _engine()
    assert engine.pre_trade_check(
        equity=Decimal("1000"), order_notional=Decimal("50"), open_positions=0
    ).passed
    assert not engine.pre_trade_check(
        equity=Decimal("100"), order_notional=Decimal("50"), open_positions=0
    ).passed


def test_open_position_cap_is_enforced():
    r = _engine().pre_trade_check(
        equity=Decimal("1000"), order_notional=Decimal("10"), open_positions=3
    )
    assert not r.passed
    assert r.rule == "pre_trade_open_positions"


def test_zero_equity_is_refused():
    r = _engine().pre_trade_check(
        equity=Decimal("0"), order_notional=Decimal("1"), open_positions=0
    )
    assert not r.passed
    assert r.rule == "pre_trade_equity"


# ---------------------------------------------------------------------------
# 2. daily loss limit
# ---------------------------------------------------------------------------


def test_daily_loss_limit_fires_at_the_threshold():
    checks = _engine().evaluate(
        equity=Decimal("980"),
        positions=[],
        prices={},
        peak_equity=Decimal("1000"),
        day_start_equity=Decimal("1000"),
    )
    daily = [c for c in checks if c.rule == "daily_loss_limit"]
    assert daily, "daily loss limit did not fire at -2%"
    assert not daily[0].passed
    assert daily[0].severity == "critical"


def test_daily_loss_limit_does_not_fire_inside_the_band():
    checks = _engine().evaluate(
        equity=Decimal("990"),
        positions=[],
        prices={},
        peak_equity=Decimal("1000"),
        day_start_equity=Decimal("1000"),
    )
    daily = [c for c in checks if c.rule == "daily_loss_limit"]
    assert daily and daily[0].passed


def test_daily_loss_limit_is_measured_from_the_day_start_not_the_peak():
    """A -1% day after a -8% week must not trip a 2% *daily* limit."""
    checks = _engine().evaluate(
        equity=Decimal("910"),
        positions=[],
        prices={},
        peak_equity=Decimal("1000"),
        day_start_equity=Decimal("920"),
    )
    daily = [c for c in checks if c.rule == "daily_loss_limit"]
    assert daily and daily[0].passed, "daily limit used the peak instead of the day start"


# ---------------------------------------------------------------------------
# 3. drawdown limit
# ---------------------------------------------------------------------------


def test_drawdown_limit_fires_from_peak():
    checks = _engine().evaluate(
        equity=Decimal("890"),
        positions=[],
        prices={},
        peak_equity=Decimal("1000"),
        day_start_equity=Decimal("900"),
    )
    dd = [c for c in checks if c.rule == "max_drawdown"]
    assert dd, "drawdown limit did not fire at -11%"
    assert not dd[0].passed


def test_drawdown_limit_does_not_fire_inside_the_band():
    checks = _engine().evaluate(
        equity=Decimal("950"),
        positions=[],
        prices={},
        peak_equity=Decimal("1000"),
        day_start_equity=Decimal("960"),
    )
    dd = [c for c in checks if c.rule == "max_drawdown"]
    assert dd and dd[0].passed


# ---------------------------------------------------------------------------
# 4. kill switch
# ---------------------------------------------------------------------------


def test_kill_switch_blocks_the_agent_cycle(client, trader, state_dir):
    h = trader["headers"]
    client.patch("/api/v1/agent/config", json={"enabled": True}, headers=h)
    client.post("/api/v1/agent/kill-switch?engage=true", headers=h)

    run = client.post("/api/v1/agent/run", headers=h).json()
    assert run["status"] == "blocked"
    assert run["proposals"] == []


def test_kill_switch_blocks_auto_trade(client, trader, state_dir):
    h = trader["headers"]
    client.put(
        "/api/v1/settings",
        json={"key": "auto_trade_enabled", "value": True},
        headers=h,
    )
    client.post("/api/v1/agent/kill-switch?engage=true", headers=h)

    result = client.post("/api/v1/agent/auto-trade/run", headers=h).json()
    assert result["ran"] is False
    assert "kill switch" in result["reason"]
    assert result["executed"] == 0


def test_kill_switch_also_disables_the_agent(client, trader, state_dir):
    """Engaging the switch must not leave `enabled` true behind it."""
    h = trader["headers"]
    client.patch("/api/v1/agent/config", json={"enabled": True}, headers=h)
    body = client.post("/api/v1/agent/kill-switch?engage=true", headers=h).json()
    assert body["kill_switch"] is True
    assert body["enabled"] is False


def test_kill_switch_is_audited(client, admin, state_dir):
    h = admin["headers"]
    client.post("/api/v1/agent/kill-switch?engage=true", headers=h)
    audit = client.get("/api/v1/audit", headers=h).json()
    assert any(a["action"] == "agent.kill_switch" for a in audit)


# ---------------------------------------------------------------------------
# 5. denylist
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "place_order",
        "place order",
        "submit_order",
        "create_order",
        "cancel_order",
        "sign_transaction",
        "send_transaction",
        "withdraw_funds",
        "transfer_funds",
        "set_leverage",
        "private_key",
        "api_secret",
        "enable_live_trading",
        "live_order",
    ],
)
def test_denylist_catches_every_live_capability(text):
    assert find_denylisted_term([text]) is not None, f"{text!r} slipped through the denylist"


@pytest.mark.parametrize(
    "text",
    [
        "withdrawal_history",
        "transfer_list",
        "order_status",
        "position_summary",
        "market_data_report",
    ],
)
def test_denylist_allows_read_only_lookalikes(text):
    """A read about withdrawals is not a withdrawal."""
    assert find_denylisted_term([text]) is None, f"{text!r} was wrongly refused"


def test_live_effect_is_not_an_allowed_effect():
    assert "live" not in ALLOWED_EFFECTS
    assert ALLOWED_EFFECTS == frozenset({"read", "paper"})


def test_denylist_covers_the_whole_boundary():
    """Every capability the boundary names must have a denylist term."""
    required = {
        "order": ("place_order", "submit_order", "create_order"),
        "withdraw": ("withdraw",),
        "transfer": ("transfer",),
        "leverage": ("set_leverage", "change_leverage"),
        "key": ("private_key", "api_secret"),
    }
    for concept, terms in required.items():
        assert any(t in LIVE_TRADING_DENYLIST for t in terms), (
            f"no denylist term covers {concept}"
        )


def test_validate_tool_call_refuses_a_live_tool():
    with pytest.raises(DenylistViolation):
        validate_tool_call("place_order", {"symbol": "BTCUSDT", "side": "buy"})


def test_validate_tool_call_allows_a_paper_tool():
    # A paper order tool is inside the boundary and must not be refused.
    validate_tool_call("paper_order", {"symbol": "BTCUSDT", "side": "buy"})


def test_denylist_endpoint_reports_it_is_enforced(client, trader, state_dir):
    body = client.get("/api/v1/tools/denylist", headers=trader["headers"]).json()
    assert body["enforced"] is True
    assert "place_order" in body["denylist"]
    assert "withdraw" in body["denylist"]


def test_no_registered_tool_declares_a_live_effect(client, trader, state_dir):
    tools = client.get("/api/v1/tools", headers=trader["headers"]).json()["tools"]
    assert tools
    for tool in tools:
        assert tool["effect"] in ALLOWED_EFFECTS, (
            f"{tool['name']} declares effect {tool['effect']!r}"
        )
