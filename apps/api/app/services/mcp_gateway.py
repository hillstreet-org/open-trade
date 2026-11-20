"""The MCP gateway: inbound server and outbound client.

Why this module exists
----------------------
Before this module the platform could *register* an MCP server row and list its
declared tools, but nothing ever served a tool call. A registered "inbound"
server had no endpoint to connect to, and an "outbound" server was never
contacted. The Integrations page therefore showed a name and a tool list that
did not correspond to anything callable.

This module closes that gap with the two halves the model actually needs:

* **Inbound** - :func:`handle_jsonrpc` implements the MCP JSON-RPC surface
  (``initialize``, ``tools/list``, ``tools/call``, ``ping``) over the tools in
  :data:`INBOUND_TOOLS`. An external agent (ChatGPT plugin, Claude, Hermes)
  POSTs to ``/api/v1/mcp/{slug}`` with a personal token and gets real data.
* **Outbound** - :func:`call_outbound` performs a JSON-RPC ``tools/call``
  against a remote MCP server (Sentry, Binance public data, ...) and returns
  the result, so our own agent can use a server it does not host.

The paper-only boundary
-----------------------
Every inbound tool is declared with an ``effect`` of ``read`` or ``paper``.
There is no tool here that can place a live order, move funds, or reach an
exchange key - and :func:`_assert_safe` refuses to register one if a future
edit tries. That is the same guarantee the agent tool gateway enforces, applied
at the MCP edge so an external agent cannot route around it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Mapping

import httpx

#: The live-trading denylist is defined once, in ``tool_contracts``, and imported
#: here. It used to be a second hand-maintained copy, which is exactly how two
#: edges drift apart: a term added to one and forgotten in the other. There is
#: now a single source of truth, and this module keeps the name for readability.
from .tool_contracts import LIVE_TRADING_DENYLIST as FORBIDDEN_NAME_PARTS
from .tool_contracts import denied_term as _denied_term

logger = logging.getLogger(__name__)

#: Effects an inbound tool may declare. ``live`` is deliberately absent.
ALLOWED_EFFECTS = frozenset({"read", "paper"})


class McpError(Exception):
    """A JSON-RPC level error, carrying the numeric code MCP expects."""

    def __init__(self, code: int, message: str, data: Any | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


@dataclass(frozen=True)
class InboundTool:
    """One callable tool exposed to an external agent."""

    name: str
    description: str
    #: JSON Schema for the arguments. Kept small and explicit.
    input_schema: Mapping[str, Any]
    #: ``read`` or ``paper``. Never ``live``.
    effect: str
    #: The permission a caller's token must hold.
    permission: str
    handler: Callable[..., Awaitable[Any]] = field(repr=False)


def _assert_safe(tool: InboundTool) -> None:
    if tool.effect not in ALLOWED_EFFECTS:
        raise ValueError(
            f"tool {tool.name!r} declares effect {tool.effect!r}; "
            f"only {sorted(ALLOWED_EFFECTS)} are permitted"
        )
    term = _denied_term(tool.name, tool.description)
    if term is not None:
        raise ValueError(f"tool {tool.name!r} looks live-trading capable ({term!r})")


# ---------------------------------------------------------------------------
# Inbound tool implementations
# ---------------------------------------------------------------------------
#
# Each handler receives ``(db, user, arguments)`` and returns JSON-serialisable
# data. They call the same services the REST API calls, so an external agent
# sees exactly what the dashboard sees - no second source of truth.


async def _tool_get_price(db, user, args: Mapping[str, Any]) -> Any:
    from . import market_service

    symbol = str(args.get("symbol") or "BTCUSDT").upper()
    price = await market_service().get_price(symbol)
    return {"symbol": symbol, "price": str(price), "quote": "USDT", "simulated": True}


async def _tool_get_candles(db, user, args: Mapping[str, Any]) -> Any:
    from . import market_service

    symbol = str(args.get("symbol") or "BTCUSDT").upper()
    interval = str(args.get("interval") or "1h")
    limit = max(1, min(500, int(args.get("limit") or 50)))
    candles = await market_service().get_candles(symbol, interval, limit=limit)
    return {
        "symbol": symbol,
        "interval": interval,
        "candles": [
            {
                "open_time": c.open_time.isoformat() if hasattr(c.open_time, "isoformat") else str(c.open_time),
                "open": str(c.open),
                "high": str(c.high),
                "low": str(c.low),
                "close": str(c.close),
                "volume": str(c.volume),
            }
            for c in candles
        ],
    }


async def _tool_get_portfolio(db, user, args: Mapping[str, Any]) -> Any:
    from . import market_service
    from . import trading as trading_svc
    from ..models import Position as PositionRow, TradingAccount
    from sqlalchemy import select

    account = db.scalar(
        select(TradingAccount).where(
            TradingAccount.user_id == user.id, TradingAccount.is_active.is_(True)
        )
    )
    if account is None:
        return {"ok": False, "error": "no active trading account for this user"}
    engine = trading_svc.load_engine(account)
    positions = list(db.scalars(select(PositionRow).where(PositionRow.account_id == account.id)))
    prices: dict[str, Any] = {}
    for p in positions:
        try:
            prices[p.symbol] = await market_service().get_price(p.symbol)
        except Exception:  # noqa: BLE001 - a stale mark is better than no portfolio
            prices[p.symbol] = p.last_mark
    snap = engine.snapshot(prices)
    return {
        "account_id": account.id,
        "name": account.name,
        "cash": str(snap.cash),
        "equity": str(snap.equity),
        "realized_pnl": str(snap.realized_pnl),
        "unrealized_pnl": str(snap.unrealized_pnl),
        "total_return_pct": str(snap.total_return_pct),
        "positions": [
            {
                "symbol": p.symbol,
                "quantity": str(p.quantity),
                "average_cost": str(p.average_cost),
            }
            for p in positions
            if p.quantity > 0
        ],
        "simulated": True,
    }


async def _tool_get_health(db, user, args: Mapping[str, Any]) -> Any:
    from ..routers.health import health as health_endpoint

    out = health_endpoint(db)
    return out.model_dump(mode="json") if hasattr(out, "model_dump") else out


async def _tool_list_notifications(db, user, args: Mapping[str, Any]) -> Any:
    from ..models import Notification
    from sqlalchemy import select

    limit = max(1, min(100, int(args.get("limit") or 20)))
    rows = db.scalars(
        select(Notification)
        .where(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
        .limit(limit)
    ).all()
    return {
        "notifications": [
            {
                "id": r.id,
                "category": r.category,
                "severity": r.severity,
                "title": r.title,
                "body": r.body,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


async def _tool_run_paper_cycle(db, user, args: Mapping[str, Any]) -> Any:
    """Trigger one simulated decision cycle. Never contacts an exchange."""
    from . import auto_trade
    from . import market_service

    result = await auto_trade.run_cycle_for_user(
        db, user_id=user.id, market=market_service(), force=True
    )
    return {
        "user_id": result.user_id,
        "account_id": result.account_id,
        "reason": result.reason,
        "simulated": True,
    }


def _risk_checks_payload(checks: list[Any]) -> list[dict[str, Any]]:
    """Serialise risk checks exactly as the /risk/summary route does.

    ``RiskCheck`` has no ``code`` field, so reading one with ``getattr``
    silently produced ``{"code": null, ...}`` for every check and dropped
    ``rule`` and ``passed``. Reusing ``to_dict`` keeps the MCP tool and the
    REST route on one shape instead of two that can drift apart.
    """
    return [c.to_dict() for c in checks]


async def _tool_get_risk(db, user, args: Mapping[str, Any]) -> Any:
    """Risk summary, computed the same way the /risk/summary route does."""
    from decimal import Decimal

    from sqlalchemy import select

    from ..models import Position as PositionRow, TradingAccount
    from . import market_service
    from .risk import RiskEngine, peak_and_day_start
    from .trading import load_engine

    account = db.scalar(
        select(TradingAccount).where(
            TradingAccount.user_id == user.id, TradingAccount.is_active.is_(True)
        )
    )
    if account is None:
        return {"ok": False, "error": "no active trading account for this user"}

    engine = load_engine(account)
    positions = list(db.scalars(select(PositionRow).where(PositionRow.account_id == account.id)))
    prices: dict[str, Decimal] = {}
    for p in positions:
        try:
            prices[p.symbol] = Decimal(str(await market_service().get_price(p.symbol)))
        except Exception:  # noqa: BLE001
            prices[p.symbol] = p.last_mark
    snap = engine.snapshot(prices)
    peak, day_start = peak_and_day_start(db, account.id)
    checks = RiskEngine().evaluate(
        equity=snap.equity,
        positions=positions,
        prices=prices,
        peak_equity=peak,
        day_start_equity=day_start,
    )
    return {
        "account_id": account.id,
        "equity": str(snap.equity),
        "checks": _risk_checks_payload(checks),
        "simulated": True,
    }


INBOUND_TOOLS: dict[str, InboundTool] = {}


def _register(tool: InboundTool) -> None:
    _assert_safe(tool)
    INBOUND_TOOLS[tool.name] = tool


_register(
    InboundTool(
        name="get_price",
        description="Current simulated mark price for a symbol (public Binance spot data).",
        input_schema={
            "type": "object",
            "properties": {"symbol": {"type": "string", "description": "e.g. BTCUSDT"}},
        },
        effect="read",
        permission="market:read",
        handler=_tool_get_price,
    )
)
_register(
    InboundTool(
        name="get_candles",
        description="Historical OHLCV candles for a symbol and interval.",
        input_schema={
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "interval": {"type": "string", "description": "1m, 5m, 1h, 1d ..."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500},
            },
        },
        effect="read",
        permission="market:read",
        handler=_tool_get_candles,
    )
)
_register(
    InboundTool(
        name="get_portfolio",
        description="The caller's simulated portfolio: cash, equity, P&L and open positions.",
        input_schema={"type": "object", "properties": {}},
        effect="read",
        permission="portfolio:read",
        handler=_tool_get_portfolio,
    )
)
_register(
    InboundTool(
        name="get_health",
        description="Platform health: database, market feed, scheduler, agent queue.",
        input_schema={"type": "object", "properties": {}},
        effect="read",
        permission="market:read",
        handler=_tool_get_health,
    )
)
_register(
    InboundTool(
        name="list_notifications",
        description="Recent notifications for the caller's account.",
        input_schema={
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100}},
        },
        effect="read",
        permission="notifications:read",
        handler=_tool_list_notifications,
    )
)
_register(
    InboundTool(
        name="get_risk",
        description="Risk limits, current exposure and kill-switch state.",
        input_schema={"type": "object", "properties": {}},
        effect="read",
        permission="risk:read",
        handler=_tool_get_risk,
    )
)
_register(
    InboundTool(
        name="run_paper_cycle",
        description=(
            "Run one simulated decision cycle. Produces a paper proposal only; "
            "no order reaches any exchange."
        ),
        input_schema={"type": "object", "properties": {}},
        effect="paper",
        permission="agent:write",
        handler=_tool_run_paper_cycle,
    )
)


def tool_catalogue() -> list[dict[str, Any]]:
    """The MCP ``tools/list`` payload."""
    return [
        {
            "name": t.name,
            "description": t.description,
            "inputSchema": dict(t.input_schema),
            "annotations": {"effect": t.effect, "permission": t.permission},
        }
        for t in INBOUND_TOOLS.values()
    ]


# ---------------------------------------------------------------------------
# Inbound JSON-RPC
# ---------------------------------------------------------------------------

PROTOCOL_VERSION = "2024-11-05"


async def handle_jsonrpc(
    payload: Mapping[str, Any],
    *,
    db,
    user,
    granted: set[str],
    server_name: str,
) -> dict[str, Any]:
    """Handle one JSON-RPC request and return the response object.

    ``granted`` is the caller's effective permission set (role ∩ token scopes),
    so an external agent is held to exactly the same authority as the dashboard
    session that minted its token.
    """
    req_id = payload.get("id")
    method = payload.get("method")
    params = payload.get("params") or {}

    def ok(result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def err(code: int, message: str, data: Any | None = None) -> dict[str, Any]:
        error: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": req_id, "error": error}

    if method == "initialize":
        return ok(
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": server_name, "version": "1.0.0"},
                "instructions": (
                    "Open Trade MCP server. Paper trading only: every balance, order "
                    "and fill is simulated. No tool can place a live order, move funds "
                    "or reach an exchange private key."
                ),
            }
        )

    if method in {"notifications/initialized", "initialized"}:
        # A notification has no id and expects no response body.
        return {}

    if method == "ping":
        return ok({})

    if method == "tools/list":
        return ok({"tools": tool_catalogue()})

    if method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        tool = INBOUND_TOOLS.get(name)
        if tool is None:
            return err(-32602, f"unknown tool {name!r}", {"available": sorted(INBOUND_TOOLS)})
        if tool.permission not in granted:
            return err(
                -32003,
                f"this token lacks permission {tool.permission!r}",
                {"required": tool.permission},
            )
        try:
            result = await tool.handler(db, user, arguments)
        except Exception as exc:  # noqa: BLE001 - a tool failure is data, not a crash
            logger.warning("mcp tool %s failed", name, exc_info=True)
            return ok(
                {
                    "content": [{"type": "text", "text": f"tool error: {exc}"}],
                    "isError": True,
                }
            )
        return ok(
            {
                "content": [{"type": "text", "text": _as_text(result)}],
                "structuredContent": result if isinstance(result, (dict, list)) else None,
                "isError": False,
            }
        )

    return err(-32601, f"method {method!r} not found")


def _as_text(value: Any) -> str:
    import json

    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=str, indent=2)
    except (TypeError, ValueError):
        return str(value)


# ---------------------------------------------------------------------------
# Outbound client
# ---------------------------------------------------------------------------


async def call_outbound(
    endpoint_url: str,
    tool_name: str,
    arguments: Mapping[str, Any] | None = None,
    *,
    auth_header: str | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Call a remote MCP server's ``tools/call`` and return its result.

    Returns a dict with ``ok`` and either ``result`` or ``error``. It never
    raises for a remote failure: an unreachable vendor is a status the caller
    records, not an exception that breaks a page.
    """
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": dict(arguments or {})},
    }
    headers = {"content-type": "application/json", "accept": "application/json"}
    if auth_header:
        headers["authorization"] = auth_header
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            resp = await client.post(endpoint_url, json=body, headers=headers)
    except httpx.HTTPError as exc:
        return {"ok": False, "error": f"transport error: {exc}"}

    if resp.status_code >= 400:
        return {
            "ok": False,
            "error": f"HTTP {resp.status_code}",
            "body": resp.text[:500],
        }
    try:
        data = resp.json()
    except ValueError:
        return {"ok": False, "error": "response was not JSON", "body": resp.text[:500]}
    if "error" in data:
        return {"ok": False, "error": data["error"]}
    return {"ok": True, "result": data.get("result")}


async def probe_outbound(
    endpoint_url: str, *, auth_header: str | None = None, timeout: float = 10.0
) -> dict[str, Any]:
    """``tools/list`` against a remote server, used by the Integrations page."""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    headers = {"content-type": "application/json", "accept": "application/json"}
    if auth_header:
        headers["authorization"] = auth_header
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            resp = await client.post(endpoint_url, json=body, headers=headers)
    except httpx.HTTPError as exc:
        return {"ok": False, "error": f"transport error: {exc}"}
    if resp.status_code >= 400:
        return {"ok": False, "error": f"HTTP {resp.status_code}", "body": resp.text[:300]}
    try:
        data = resp.json()
    except ValueError:
        return {"ok": False, "error": "response was not JSON"}
    if "error" in data:
        return {"ok": False, "error": data["error"]}
    tools = (data.get("result") or {}).get("tools") or []
    return {"ok": True, "tools": [t.get("name") for t in tools if isinstance(t, dict)]}
