"""The live-trading denylist and the tool contracts that enforce it.

These tests are the boundary's regression net. They assert the *policy*, not an
implementation detail: a live-trading capability must be refused at contract
registration and again at call validation, and the MCP gateway must use the same
list rather than a second copy that can drift.
"""

from __future__ import annotations

import pytest

from app.services import mcp_gateway, tool_contracts


def test_denylist_covers_the_boundary_capabilities() -> None:
    """Every capability the boundary forbids is named in the denylist."""
    for term in (
        "place_order",
        "submit_order",
        "sign_order",
        "sign_transaction",
        "withdraw",
        "transfer",
        "set_leverage",
        "private_key",
        "api_secret",
        "enable_live_trading",
    ):
        assert term in tool_contracts.LIVE_TRADING_DENYLIST


def test_live_effect_is_not_a_permitted_effect() -> None:
    assert "live" not in tool_contracts.ALLOWED_EFFECTS
    assert tool_contracts.ALLOWED_EFFECTS == frozenset({"read", "paper"})


@pytest.mark.parametrize(
    "name",
    [
        "place_order",
        "submit_order",
        "cancel_order",
        "sign_transaction",
        "withdraw_funds",
        "set_leverage",
        "enable_live_trading",
    ],
)
def test_assert_safe_refuses_live_trading_tools(name: str) -> None:
    with pytest.raises(tool_contracts.DenylistViolation):
        tool_contracts.assert_safe(name, "does something", "read")


def test_assert_safe_refuses_a_live_effect() -> None:
    with pytest.raises(tool_contracts.DenylistViolation):
        tool_contracts.assert_safe("harmless_name", "harmless", "live")


def test_assert_safe_allows_a_read_tool() -> None:
    tool_contracts.assert_safe("get_price", "Current mark price", "read")


def test_read_only_lookalike_is_not_denied() -> None:
    """``withdrawal_history`` is a read; ``withdraw`` is a movement of funds."""
    assert tool_contracts.denied_term("withdrawal_history") is None
    assert tool_contracts.denied_term("withdraw_funds") == "withdraw"


def test_validate_call_refuses_a_denylisted_name() -> None:
    result = tool_contracts.validate_call("place_order", {"symbol": "BTCUSDT"})
    assert result["ok"] is False
    assert result["contract"] is None
    assert "denylist" in result["errors"][0]


def test_validate_call_accepts_a_declared_tool() -> None:
    result = tool_contracts.validate_call("get_price", {"symbol": "BTCUSDT"})
    assert result["ok"] is True
    assert result["contract"]["name"] == "get_price"


def test_validate_call_rejects_an_unknown_tool() -> None:
    result = tool_contracts.validate_call("not_a_real_tool", {})
    assert result["ok"] is False
    assert "unknown tool" in result["errors"][0]


def test_validate_call_checks_argument_types() -> None:
    result = tool_contracts.validate_call("get_candles", {"symbol": "BTCUSDT", "limit": "many"})
    assert result["ok"] is False
    assert any("limit" in e for e in result["errors"])


def test_validate_call_checks_argument_bounds() -> None:
    result = tool_contracts.validate_call("get_candles", {"symbol": "BTCUSDT", "limit": 10_000})
    assert result["ok"] is False
    assert any("<= 500" in e for e in result["errors"])


def test_every_declared_contract_passes_the_denylist() -> None:
    for contract in tool_contracts.all_contracts():
        assert contract["effect"] in tool_contracts.ALLOWED_EFFECTS
        assert tool_contracts.denied_term(contract["name"], contract["description"]) is None


def test_mcp_gateway_shares_the_same_denylist() -> None:
    """The two edges must not drift: one list, imported, not copied."""
    assert mcp_gateway.FORBIDDEN_NAME_PARTS is tool_contracts.LIVE_TRADING_DENYLIST


def test_mcp_gateway_refuses_a_live_trading_tool() -> None:
    tool = mcp_gateway.InboundTool(
        name="place_order",
        description="Place a live order",
        input_schema={"type": "object", "properties": {}},
        effect="read",
        permission="market:read",
        handler=lambda *a, **k: None,  # type: ignore[arg-type]
    )
    with pytest.raises(ValueError):
        mcp_gateway._assert_safe(tool)
