"""The live-trading denylist and the tool contracts that enforce it.

These tests are the executable form of the boundary: no tool contract, and no
inbound MCP tool, may describe a live-trading capability. If someone adds one,
this file fails before the change can merge.
"""

from __future__ import annotations

import pytest

from app.services import mcp_gateway, tool_contracts
from app.services.tool_contracts import (
    ALLOWED_EFFECTS,
    LIVE_TRADING_DENYLIST,
    ToolContract,
    assert_safe,
    denied_term,
    validate_call,
)


# ---------------------------------------------------------------------------
# The denylist itself
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("term", sorted(LIVE_TRADING_DENYLIST))
def test_every_denylist_term_is_refused(term: str) -> None:
    """Each term, on its own, must be enough to refuse a tool."""
    assert denied_term(f"do_{term}", "harmless description") == term


@pytest.mark.parametrize(
    "name",
    [
        "place_order",
        "placeOrder",
        "submit-order",
        "withdraw_funds",
        "withdrawFunds",
        "transfer_balance",
        "set_leverage",
        "sign_order",
        "create_live_order",
        "cancel_live_order",
    ],
)
def test_separator_and_case_variants_are_refused(name: str) -> None:
    """``placeOrder`` and ``place-order`` must not slip past ``place_order``."""
    assert denied_term(name, "") is not None


def test_description_is_also_scanned() -> None:
    """A harmless name with a live-trading description is still refused."""
    assert denied_term("do_thing", "places a live order on the exchange") is not None


@pytest.mark.parametrize(
    "name",
    [
        "get_price",
        "get_candles",
        "get_portfolio",
        "list_notifications",
        "get_risk",
        "run_paper_cycle",
        "withdrawal_history",
        "transfer_history",
    ],
)
def test_read_only_lookalikes_are_allowed(name: str) -> None:
    """``withdrawal_history`` is a read; only the action is denied."""
    assert denied_term(name, "read-only history") is None


# ---------------------------------------------------------------------------
# The effect vocabulary
# ---------------------------------------------------------------------------


def test_live_is_not_an_allowed_effect() -> None:
    assert "live" not in ALLOWED_EFFECTS
    assert ALLOWED_EFFECTS == frozenset({"read", "paper"})


def test_contract_with_live_effect_is_refused() -> None:
    contract = ToolContract(
        name="harmless_name",
        description="nothing to see",
        input_schema={"type": "object", "properties": {}},
        effect="live",
        permission="market:read",
    )
    with pytest.raises(ValueError, match="effect"):
        assert_safe(contract)


def test_contract_with_denied_name_is_refused() -> None:
    contract = ToolContract(
        name="place_order",
        description="places an order",
        input_schema={"type": "object", "properties": {}},
        effect="paper",
        permission="market:read",
    )
    with pytest.raises(ValueError, match="live-trading"):
        assert_safe(contract)


# ---------------------------------------------------------------------------
# Argument validation
# ---------------------------------------------------------------------------


def test_validate_call_rejects_a_wrong_type() -> None:
    contract = ToolContract(
        name="get_candles",
        description="candles",
        input_schema={
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 500}},
        },
        effect="read",
        permission="market:read",
    )
    with pytest.raises(ValueError):
        validate_call(contract, {"limit": "not-a-number"})


def test_validate_call_rejects_out_of_bounds() -> None:
    contract = ToolContract(
        name="get_candles",
        description="candles",
        input_schema={
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 500}},
        },
        effect="read",
        permission="market:read",
    )
    with pytest.raises(ValueError):
        validate_call(contract, {"limit": 10_000})


def test_validate_call_accepts_a_valid_payload() -> None:
    contract = ToolContract(
        name="get_candles",
        description="candles",
        input_schema={
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 500}},
        },
        effect="read",
        permission="market:read",
    )
    assert validate_call(contract, {"limit": 50}) == {"limit": 50}


# ---------------------------------------------------------------------------
# The MCP edge shares the one list
# ---------------------------------------------------------------------------


def test_mcp_gateway_shares_the_same_denylist() -> None:
    """The two edges must not drift: one implementation, imported, not copied."""
    assert mcp_gateway._denied_term is tool_contracts.denied_term


def test_every_registered_mcp_tool_is_safe() -> None:
    for tool in mcp_gateway.INBOUND_TOOLS.values():
        assert tool.effect in ALLOWED_EFFECTS
        assert denied_term(tool.name, tool.description) is None
