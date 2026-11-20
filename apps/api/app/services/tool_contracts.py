"""Tool contracts: JSON-Schema declarations with a hard live-trading denylist.

Why this module exists
----------------------
The MCP gateway already refuses to *register* a tool whose name looks
live-trading capable, but that check lived only at the MCP edge. A tool reached
through the Integrations connectors (Composio, Open Connect, a custom MCP
server) had no contract and no denylist, so "what a tool may do" was implicit.

This module makes it explicit and shared:

* every tool has a **JSON-Schema contract** (name, description, input schema,
  effect, the connector it belongs to);
* every contract and every call passes :func:`assert_safe`, which enforces a
  **hard denylist** of live-trading capabilities;
* :func:`validate_call` checks a call's arguments against the contract before
  anything is dispatched.

The denylist is the boundary, not a warning
-------------------------------------------
A denied name raises :class:`DenylistViolation`. There is no flag, environment
variable or role that turns it off, and no contract in this module declares an
effect other than ``read`` or ``paper``. Placing a live order, moving funds,
signing a transaction or touching an exchange private key is not "disabled by
configuration" here - it is absent from the vocabulary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping

#: Effects a tool may declare. ``live`` is deliberately not a member.
ALLOWED_EFFECTS = frozenset({"read", "paper"})

#: Hard denylist. Matched case-insensitively against the tool name and its
#: description, so a tool cannot slip through by being named innocuously while
#: describing a live order.
LIVE_TRADING_DENYLIST: tuple[str, ...] = (
    "place_order",
    "submit_order",
    "create_order",
    "cancel_order",
    "amend_order",
    "replace_order",
    "sign_order",
    "sign_transaction",
    "withdraw",
    "transfer",
    "set_leverage",
    "margin_borrow",
    "private_key",
    "api_secret",
    "live_order",
    "real_money",
    "exchange_order",
    "enable_live_trading",
)

#: Word-boundary patterns, so ``withdrawal_history`` (a read) is not confused
#: with ``withdraw`` (a movement of funds) while ``withdraw_funds`` still is.
_DENY_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(rf"(^|[^a-z0-9]){re.escape(term)}([^a-z0-9]|$)", re.IGNORECASE)
    for term in LIVE_TRADING_DENYLIST
)


class DenylistViolation(ValueError):
    """Raised when a tool name or description matches the live-trading denylist."""

    def __init__(self, subject: str, term: str) -> None:
        super().__init__(
            f"{subject!r} is refused: it matches the live-trading denylist term {term!r}. "
            "Open Trade is paper-trading only; no tool may place a live order, move funds "
            "or reach an exchange private key."
        )
        self.subject = subject
        self.term = term


def denied_term(*texts: str) -> str | None:
    """Return the first denylisted term found in any of ``texts``, else ``None``."""
    for text in texts:
        if not text:
            continue
        for pattern, term in zip(_DENY_PATTERNS, LIVE_TRADING_DENYLIST):
            if pattern.search(text):
                return term
    return None


def assert_safe(name: str, description: str = "", effect: str = "read") -> None:
    """Refuse a tool that is live-trading capable or declares a live effect."""
    if effect not in ALLOWED_EFFECTS:
        raise DenylistViolation(name, f"effect={effect}")
    term = denied_term(name, description)
    if term is not None:
        raise DenylistViolation(name, term)


@dataclass(frozen=True)
class ToolContract:
    """One tool, declared once and shared by every connector that exposes it."""

    name: str
    description: str
    input_schema: Mapping[str, Any]
    effect: str
    connector: str
    permission: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": dict(self.input_schema),
            "effect": self.effect,
            "connector": self.connector,
            "permission": self.permission,
        }


def _obj(**props: Any) -> dict[str, Any]:
    return {"type": "object", "properties": props, "additionalProperties": False}


#: The catalogue. Each entry is bound to the connector that provides it, so the
#: Integrations page and the tool gateway read the same list.
_CONTRACTS: list[ToolContract] = [
    ToolContract(
        name="get_price",
        description="Current mark price for a symbol from public Binance spot data.",
        input_schema=_obj(symbol={"type": "string", "description": "e.g. BTCUSDT"}),
        effect="read",
        connector="binance_public",
        permission="market:read",
    ),
    ToolContract(
        name="get_candles",
        description="Historical OHLCV candles for a symbol and interval.",
        input_schema=_obj(
            symbol={"type": "string"},
            interval={"type": "string", "description": "1m, 5m, 1h, 1d"},
            limit={"type": "integer", "minimum": 1, "maximum": 500},
        ),
        effect="read",
        connector="binance_public",
        permission="market:read",
    ),
    ToolContract(
        name="get_portfolio",
        description="The caller's paper portfolio: cash, equity, P&L and open positions.",
        input_schema=_obj(),
        effect="read",
        connector="open_connect",
        permission="portfolio:read",
    ),
    ToolContract(
        name="get_risk",
        description="Risk limits, current exposure and kill-switch state.",
        input_schema=_obj(),
        effect="read",
        connector="open_connect",
        permission="risk:read",
    ),
    ToolContract(
        name="list_notifications",
        description="Recent notifications for the caller's account.",
        input_schema=_obj(limit={"type": "integer", "minimum": 1, "maximum": 100}),
        effect="read",
        connector="composio",
        permission="notifications:read",
    ),
    ToolContract(
        name="run_paper_cycle",
        description="Run one simulated decision cycle. Produces a paper proposal only.",
        input_schema=_obj(),
        effect="paper",
        connector="open_connect",
        permission="agent:write",
    ),
]

#: Validate the catalogue at import time. A bad entry fails the process rather
#: than shipping a tool that should not exist.
for _contract in _CONTRACTS:
    assert_safe(_contract.name, _contract.description, _contract.effect)

CONTRACTS: dict[str, ToolContract] = {c.name: c for c in _CONTRACTS}


def all_contracts() -> list[dict[str, Any]]:
    return [c.to_dict() for c in _CONTRACTS]


def contracts_for_connector(connector: str) -> list[dict[str, Any]]:
    return [c.to_dict() for c in _CONTRACTS if c.connector == connector]


def _type_ok(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    return True


def validate_call(name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Check a tool call against its contract and the denylist.

    Returns ``{"ok": bool, "errors": [...], "contract": {...} | None}``. A
    denylisted name is an error, never a warning.
    """
    errors: list[str] = []
    term = denied_term(name)
    if term is not None:
        return {
            "ok": False,
            "errors": [f"tool {name!r} is on the live-trading denylist ({term!r})"],
            "contract": None,
        }

    contract = CONTRACTS.get(name)
    if contract is None:
        return {"ok": False, "errors": [f"unknown tool {name!r}"], "contract": None}

    args = dict(arguments or {})
    schema = contract.input_schema
    properties: Mapping[str, Any] = schema.get("properties") or {}
    required: list[str] = list(schema.get("required") or [])

    for key in required:
        if key not in args:
            errors.append(f"missing required argument {key!r}")

    if schema.get("additionalProperties") is False:
        for key in args:
            if key not in properties:
                errors.append(f"unexpected argument {key!r}")

    for key, value in args.items():
        spec = properties.get(key)
        if not isinstance(spec, dict):
            continue
        expected = spec.get("type")
        if isinstance(expected, str) and not _type_ok(value, expected):
            errors.append(f"argument {key!r} must be {expected}")
            continue
        if expected == "integer":
            minimum, maximum = spec.get("minimum"), spec.get("maximum")
            if isinstance(minimum, int) and value < minimum:
                errors.append(f"argument {key!r} must be >= {minimum}")
            if isinstance(maximum, int) and value > maximum:
                errors.append(f"argument {key!r} must be <= {maximum}")

    return {"ok": not errors, "errors": errors, "contract": contract.to_dict()}
