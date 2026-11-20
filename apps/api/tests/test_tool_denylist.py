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
        "live_order",
    ):
        assert term in tool_contracts.LIVE_TRADING_DENYLIST


def test_live_effect_is_not_a_permitted_effect() -> None:
    assert "live" not in tool_contracts.ALLOWED_EFFECTS
    assert tool_contracts.ALLOWED_EFFECTS == frozenset({"read", "paper"})


@pytest.mark.parametrize("name", list(tool_contracts.LIVE_TRADING_DENYLIST))
def test_every_denylisted_term_is_refused(name: str) -> None:
    """The whole list, not a sample: a term that does not match is dead weight."""
    with pytest.raises(tool_contracts.DenylistViolation):
        tool_contracts.assert_safe(name, "does something", "read")


@pytest.mark.parametrize(
    "name",
    ["place order", "place-order", "PLACE_ORDER", "PlaceOrder", "placeOrder"],
)
def test_separator_and_case_variants_are_refused(name: str) -> None:
    """A denylist that only matches one spelling is a denylist with a hole."""
    assert tool_contracts.denied_term(name) == "place_order"


@pytest.mark.parametrize(
    "name",
    [
        "live_order",
        "live-order",
        "LiveOrder",
        "create_live_order",
        "cancel_live_order",
        "place_live_order",
    ],
)
def test_live_order_variants_are_refused(name: str) -> None:
    """``create_live_order`` is a live action however it is spelled.

    The verb prefix (``create``/``cancel``/``place``) is not part of the
    denylisted capability, so matching the bare ``live_order`` term is what
    catches every one of them. Without that term these names were callable.
    """
    assert tool_contracts.denied_term(name) == "live_order"


def test_a_live_order_description_is_refused() -> None:
    """A read-looking name with a live-trading description is still refused."""
    assert (
        tool_contracts.denied_term("do_thing", "places a live order on the exchange")
        == "live_order"
    )


def test_assert_safe_refuses_a_live_effect() -> None:
    with pytest.raises(tool_contracts.DenylistViolation):
        tool_contracts.assert_safe("harmless_name", "harmless", "live")


def test_assert_safe_allows_a_read_tool() -> None:
    tool_contracts.assert_safe("get_price", "Current mark price", "read")


@pytest.mark.parametrize(
    "name",
    ["withdrawal_history", "transfer_history", "deposit_list", "withdraw_status"],
)
def test_read_only_lookalikes_are_not_denied(name: str) -> None:
    """``withdrawal_history`` is a read; ``withdraw`` is a movement of funds."""
    assert tool_contracts.denied_term(name) is None


@pytest.mark.parametrize("name", ["withdraw_funds", "transfer_funds", "deposit_cash"])
def test_movement_names_are_denied(name: str) -> None:
    assert tool_contracts.denied_term(name) is not None


def test_validate_call_refuses_a_denylisted_name() -> None:
    result = tool_contracts.validate_call("place_order", {"symbol": "BTCUSDT"})
    assert result["ok"] is False
    assert result["contract"] is None
    assert "denylist" in result["errors"][0]


def test_validate_call_refuses_create_live_order() -> None:
    """The same refusal must reach the call-time gate, not only the helper."""
    result = tool_contracts.validate_call("create_live_order", {"symbol": "BTCUSDT"})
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
    assert any("<= 500" in e or "maximum" in e for e in result["errors"])


def test_validate_call_checks_the_symbol_pattern() -> None:
    result = tool_contracts.validate_call("get_price", {"symbol": "btc-usdt"})
    assert result["ok"] is False
    assert any("symbol" in e for e in result["errors"])


def test_validate_call_rejects_undeclared_arguments() -> None:
    result = tool_contracts.validate_call("get_price", {"symbol": "BTCUSDT", "leverage": 10})
    assert result["ok"] is False
    assert any("unexpected argument" in e for e in result["errors"])


def test_paper_order_contract_accepts_a_valid_proposal() -> None:
    result = tool_contracts.validate_call(
        "propose_paper_order", {"symbol": "BTCUSDT", "side": "buy", "quantity": 0.1}
    )
    assert result["ok"] is True


def test_paper_order_contract_rejects_a_non_positive_quantity() -> None:
    result = tool_contracts.validate_call(
        "propose_paper_order", {"symbol": "BTCUSDT", "side": "buy", "quantity": -1}
    )
    assert result["ok"] is False


def test_every_declared_contract_passes_the_denylist() -> None:
    for contract in tool_contracts.all_contracts():
        assert contract["effect"] in tool_contracts.ALLOWED_EFFECTS
        assert tool_contracts.denied_term(contract["name"], contract["description"]) is None


def test_mcp_gateway_shares_the_same_denylist() -> None:
    """The two edges must not drift: one list, imported, not copied.

    The gateway must not keep a second copy of the denylist, and it must refuse
    every term the single shared list forbids. Asserting the behaviour across the
    whole list is stronger than checking one attribute name: it fails if a copy
    is reintroduced *or* if the gateway stops consulting the shared list.
    """
    assert not hasattr(mcp_gateway, "FORBIDDEN_NAME_PARTS"), (
        "mcp_gateway must not keep its own denylist copy; import the shared one"
    )
    for term in tool_contracts.LIVE_TRADING_DENYLIST:
        tool = mcp_gateway.InboundTool(
            name=term,
            description="does something",
            input_schema={"type": "object", "properties": {}},
            effect="read",
            permission="market:read",
            handler=lambda *a, **k: None,  # type: ignore[arg-type]
        )
        with pytest.raises(ValueError):
            mcp_gateway._assert_safe(tool)


def test_mcp_gateway_refuses_a_live_order_tool() -> None:
    """``create_live_order`` must be refused at the inbound MCP edge too."""
    tool = mcp_gateway.InboundTool(
        name="create_live_order",
        description="Create a live order",
        input_schema={"type": "object", "properties": {}},
        effect="read",
        permission="market:read",
        handler=lambda *a, **k: None,  # type: ignore[arg-type]
    )
    with pytest.raises(ValueError):
        mcp_gateway._assert_safe(tool)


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
