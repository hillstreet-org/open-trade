"""Tool contracts: JSON-Schema declarations with a hard live-trading denylist.

Every tool the agent layer may call is declared here, once, with:

* a JSON-Schema ``input_schema`` describing its arguments;
* an ``effect`` - ``read`` or ``paper``. There is no ``live`` effect: the
  vocabulary itself cannot express a real-money action;
* the permission scope a caller must hold;
* the connector (Integrations page) that supplies it, when it comes from one.

Two enforcement points use this module:

1. :func:`assert_safe` runs at registration, so a contract that looks
   live-trading capable cannot be declared at all.
2. :func:`validate_call` runs before dispatch, so a call is checked against the
   denylist *and* its declared schema before anything executes.

The denylist is the boundary in code. It is deliberately a denylist of
*capabilities* rather than an allowlist of names, because a new read-only tool
should not need a code change to become callable, while a new order-placing tool
must fail closed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

#: Capabilities that would cross the paper-trading boundary. Matched on word
#: boundaries against a tool's name and description, so ``withdrawal_history``
#: (a read) is not caught by ``withdraw`` while ``withdraw_funds`` is.
LIVE_TRADING_DENYLIST: tuple[str, ...] = (
    "place_order",
    "submit_order",
    "create_order",
    "cancel_order",
    "amend_order",
    "sign_order",
    "sign_transaction",
    "send_transaction",
    "broadcast_transaction",
    "withdraw",
    "transfer",
    "deposit",
    "set_leverage",
    "change_leverage",
    "margin_borrow",
    "private_key",
    "api_secret",
    "enable_live_trading",
    "live_order",
)

#: The only effects a tool may declare. ``live`` is intentionally absent.
ALLOWED_EFFECTS: frozenset[str] = frozenset({"read", "paper"})


class DenylistViolation(ValueError):
    """Raised when a tool contract or call would cross the trading boundary."""


def _pattern(term: str) -> re.Pattern[str]:
    # ``_`` is a word character, so ``\b`` does not fire between ``withdraw``
    # and ``_funds``. Both the haystack and the term are normalised to spaces
    # before matching, so the term must be built with a separator class rather
    # than a literal underscore - otherwise ``place_order`` would only ever
    # match a literal ``place_order`` and miss ``place order``.
    body = r"[\s_-]+".join(re.escape(part) for part in re.split(r"[_-]+", term))
    return re.compile(rf"(?:^|[^a-z0-9]){body}(?:$|[^a-z0-9])", re.IGNORECASE)


_PATTERNS = tuple((term, _pattern(term)) for term in LIVE_TRADING_DENYLIST)

#: Suffixes that turn a denylisted verb into a read. ``withdrawal_history`` and
#: ``transfer_list`` describe past movements; they do not move anything. Without
#: this, a legitimate read tool would be refused and the boundary would be
#: worked around rather than respected.
_READ_SUFFIXES: tuple[str, ...] = ("history", "list", "status", "info", "summary", "report")


def _normalise(text: str) -> str:
    """Split camelCase and treat ``_``/``-`` as separators."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return spaced.replace("_", " ").replace("-", " ")


def denied_term(*texts: str | None) -> str | None:
    """Return the first denylisted term found in ``texts``, or ``None``.

    ``place_order``, ``place-order``, ``place order`` and ``PlaceOrder`` all
    match the same entry. A name whose last word is a read suffix
    (``withdrawal_history``) is a read and is not denied.
    """
    haystack = _normalise(" ".join(t for t in texts if t))
    words = haystack.lower().split()
    if words and words[-1] in _READ_SUFFIXES:
        return None
    for term, pattern in _PATTERNS:
        if pattern.search(haystack):
            return term
    return None


def assert_safe(name: str, description: str = "", effect: str = "read") -> None:
    """Refuse a tool that would cross the boundary.

    Called at registration and again at call time. Failing closed here is the
    whole point: a tool that cannot be described safely cannot be run.
    """
    if effect not in ALLOWED_EFFECTS:
        raise DenylistViolation(
            f"effect {effect!r} is not permitted; allowed effects are "
            f"{sorted(ALLOWED_EFFECTS)}"
        )
    term = denied_term(name, description)
    if term is not None:
        raise DenylistViolation(
            f"tool {name!r} looks live-trading capable (matched {term!r}); "
            "the paper-trading boundary forbids it"
        )


@dataclass(frozen=True, slots=True)
class ToolContract:
    """One declared tool."""

    name: str
    description: str
    effect: str
    permission: str
    input_schema: Mapping[str, Any]
    connector: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "effect": self.effect,
            "permission": self.permission,
            "input_schema": dict(self.input_schema),
            "connector": self.connector,
        }


def _obj(properties: Mapping[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": dict(properties),
        "required": required or [],
        "additionalProperties": False,
    }


_SYMBOL = {"type": "string", "pattern": "^[A-Z0-9]{5,20}$", "description": "Trading pair, e.g. BTCUSDT"}

_CONTRACTS: tuple[ToolContract, ...] = (
    ToolContract(
        name="get_price",
        description="Current mark price for a symbol from the public market-data feed.",
        effect="read",
        permission="market:read",
        input_schema=_obj({"symbol": _SYMBOL}, ["symbol"]),
        connector="binance_public_data",
    ),
    ToolContract(
        name="get_candles",
        description="Recent OHLCV candles for a symbol.",
        effect="read",
        permission="market:read",
        input_schema=_obj(
            {
                "symbol": _SYMBOL,
                "interval": {
                    "type": "string",
                    "enum": ["1m", "5m", "15m", "1h", "4h", "1d"],
                    "default": "1h",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100},
            },
            ["symbol"],
        ),
        connector="binance_public_data",
    ),
    ToolContract(
        name="get_portfolio",
        description="Current paper portfolio: cash, positions and equity.",
        effect="read",
        permission="portfolio:read",
        input_schema=_obj({}),
    ),
    ToolContract(
        name="get_bot_history",
        description="Recent agent runs and their decisions.",
        effect="read",
        permission="agent:read",
        input_schema=_obj(
            {"limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50}}
        ),
    ),
    ToolContract(
        name="get_earnings",
        description="Realised and unrealised paper P&L.",
        effect="read",
        permission="analytics:read",
        input_schema=_obj({}),
    ),
    ToolContract(
        name="propose_paper_order",
        description=(
            "Propose a simulated order. The risk engine and the simulation engine "
            "decide whether it becomes a fill; nothing reaches a real venue."
        ),
        effect="paper",
        permission="strategy:write",
        input_schema=_obj(
            {
                "symbol": _SYMBOL,
                "side": {"type": "string", "enum": ["buy", "sell"]},
                "quantity": {"type": "number", "exclusiveMinimum": 0},
                "rationale": {"type": "string", "maxLength": 2000},
            },
            ["symbol", "side", "quantity"],
        ),
    ),
    ToolContract(
        name="list_connectors",
        description="List the Integrations connectors and their connection state.",
        effect="read",
        permission="integrations:read",
        input_schema=_obj({}),
    ),
    ToolContract(
        name="sync_connector",
        description="Pull the latest data from a connected third-party app.",
        effect="read",
        permission="integrations:write",
        input_schema=_obj(
            {"slug": {"type": "string", "minLength": 1, "maxLength": 64}}, ["slug"]
        ),
    ),
)

# Registration-time enforcement: a contract that cannot be described safely
# cannot exist. This runs on import, so a bad contract fails the process rather
# than waiting for a call.
for _contract in _CONTRACTS:
    assert_safe(_contract.name, _contract.description, _contract.effect)

_BY_NAME: dict[str, ToolContract] = {c.name: c for c in _CONTRACTS}


def all_contracts() -> list[dict[str, Any]]:
    return [c.to_dict() for c in _CONTRACTS]


def get_contract(name: str) -> ToolContract | None:
    return _BY_NAME.get(name)


def _check_type(value: Any, spec: Mapping[str, Any]) -> str | None:
    expected = spec.get("type")
    if expected == "string" and not isinstance(value, str):
        return f"expected string, got {type(value).__name__}"
    if expected == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
        return f"expected integer, got {type(value).__name__}"
    if expected == "number" and (not isinstance(value, (int, float)) or isinstance(value, bool)):
        return f"expected number, got {type(value).__name__}"
    if expected == "boolean" and not isinstance(value, bool):
        return f"expected boolean, got {type(value).__name__}"
    return None


def validate_call(name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Validate a call against the denylist and the declared schema.

    Returns ``{"ok": bool, "contract": dict | None, "errors": [str]}``. It never
    raises: the caller decides what to do with a refusal, and a refusal is
    always ``ok=False`` with a reason.
    """
    errors: list[str] = []

    term = denied_term(name)
    if term is not None:
        return {
            "ok": False,
            "contract": None,
            "errors": [f"tool {name!r} is on the live-trading denylist ({term!r})"],
        }

    contract = _BY_NAME.get(name)
    if contract is None:
        return {"ok": False, "contract": None, "errors": [f"unknown tool {name!r}"]}

    args = dict(arguments or {})
    schema = contract.input_schema
    properties: Mapping[str, Any] = schema.get("properties", {})
    required: list[str] = list(schema.get("required", []))

    for key in required:
        if key not in args:
            errors.append(f"missing required argument {key!r}")

    if schema.get("additionalProperties") is False:
        for key in args:
            if key not in properties:
                errors.append(f"unexpected argument {key!r}")

    for key, value in args.items():
        spec = properties.get(key)
        if spec is None:
            continue
        type_error = _check_type(value, spec)
        if type_error:
            errors.append(f"{key}: {type_error}")
            continue
        if "enum" in spec and value not in spec["enum"]:
            errors.append(f"{key}: {value!r} is not one of {spec['enum']}")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in spec and value < spec["minimum"]:
                errors.append(f"{key}: {value} is below the minimum {spec['minimum']}")
            if "maximum" in spec and value > spec["maximum"]:
                errors.append(f"{key}: {value} is above the maximum {spec['maximum']}")
            if "exclusiveMinimum" in spec and value <= spec["exclusiveMinimum"]:
                errors.append(f"{key}: {value} must be greater than {spec['exclusiveMinimum']}")
        if isinstance(value, str):
            if "minLength" in spec and len(value) < spec["minLength"]:
                errors.append(f"{key}: shorter than {spec['minLength']}")
            if "maxLength" in spec and len(value) > spec["maxLength"]:
                errors.append(f"{key}: longer than {spec['maxLength']}")
            if "pattern" in spec and not re.match(spec["pattern"], value):
                errors.append(f"{key}: does not match {spec['pattern']}")

    return {"ok": not errors, "contract": contract.to_dict(), "errors": errors}
