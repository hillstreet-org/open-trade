"""Custom MCP servers and personal tokens.

Two things an external agent needs to work with this platform:

* **A custom MCP server** it can connect to (inbound), or that our agent can
  call (outbound). Modelled on Binance's agent-native MCP server: a named
  endpoint, a transport, a direction and a declared tool list.
* **A personal / developer token** to authenticate with. Only a SHA-256 hash is
  stored; the plaintext is shown once at creation.

The scope catalogue is the safety boundary. It contains no scope that could
place a live order, move funds, or reach an exchange private key - so a token
cannot be minted with more power than the platform itself has.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..db import get_db
from ..models import McpServer, PersonalToken
from ..security import client_ip, permissions_for, require_permission

router = APIRouter(prefix="/integrations", tags=["integrations"])

# Every scope a token may hold. Note what is absent: no trading, no withdrawal,
# no transfer, no key access. That absence is the guarantee.
#
# ``admin`` is the "all in" scope: it grants every permission the account's role
# already has, so a token can drive the whole platform exactly as its owner can.
# It is still bounded by the role - and the role permission set contains no
# live-trading, withdrawal, transfer or key-access entry - so even a full-admin
# token cannot place a live order or move funds.
SCOPES: list[dict] = [
    {
        "id": "admin",
        "label": "Full admin control (all in)",
        "description": (
            "Every permission this account's role holds, so the token can do "
            "anything the account can. Still bounded by the role, and still "
            "unable to reach live trading, withdrawals, transfers or keys."
        ),
        "full_access": True,
    },
    {"id": "market:read", "label": "Read market data", "description": "Prices, candles, exchange info."},
    {"id": "portfolio:read", "label": "Read portfolio", "description": "Simulated balances and positions."},
    {"id": "portfolio:write", "label": "Trade the virtual portfolio", "description": "Place simulated orders and reset the paper account."},
    {"id": "orders:write", "label": "Place simulated orders", "description": "Simulated fills only; no exchange is contacted."},
    {"id": "analytics:read", "label": "Read analytics", "description": "Performance, earnings, reconciliation."},
    {"id": "agent:read", "label": "Read agent runs", "description": "Run history, decisions and evidence."},
    {"id": "agent:write", "label": "Run the agent", "description": "Trigger a paper-trading cycle."},
    {"id": "agent:admin", "label": "Administer the agent layer", "description": "Providers, knowledge, skills and findings."},
    {"id": "risk:read", "label": "Read risk", "description": "Risk limits, exposure and kill switch state."},
    {"id": "risk:write", "label": "Change risk limits", "description": "Adjust the limits applied to future simulated orders."},
    {"id": "notifications:read", "label": "Read notifications", "description": "Alerts and summaries."},
    {"id": "notifications:write", "label": "Manage notifications", "description": "Mark read, change preferences."},
    {"id": "journal:read", "label": "Read the trade journal", "description": "Journal entries and notes."},
    {"id": "journal:write", "label": "Write the trade journal", "description": "Add and edit journal entries."},
    {"id": "strategy:read", "label": "Read strategies", "description": "Strategy definitions and versions."},
    {"id": "strategy:write", "label": "Edit strategies", "description": "Create and change strategy definitions."},
    {"id": "backtest:run", "label": "Run backtests", "description": "Backtest a strategy against historical data."},
    {"id": "integrations:read", "label": "Read integrations", "description": "MCP servers and token metadata."},
    {"id": "integrations:write", "label": "Manage integrations", "description": "Add MCP servers, mint and revoke tokens."},
    {"id": "settings:read", "label": "Read settings", "description": "Simulation and risk settings."},
    {"id": "settings:write", "label": "Change settings", "description": "Edit simulation and risk settings."},
    {"id": "audit:read", "label": "Read the audit log", "description": "The append-only audit trail and reconciliation."},
    {"id": "users:admin", "label": "Administer users", "description": "Invite users and manage accounts."},
    {"id": "profile:read", "label": "Read the profile", "description": "The account's own profile and sessions."},
    {"id": "profile:write", "label": "Edit the profile", "description": "Change the account's own profile and password."},
]
SCOPE_IDS = {s["id"] for s in SCOPES}

# Preset templates, so connecting an agent is a choice rather than a form.
TEMPLATES: list[dict] = [
    {
        "id": "chatgpt_plugin",
        "label": "ChatGPT-style plugin",
        "description": "Read-only market and portfolio access for a chat assistant.",
        "direction": "inbound",
        "scopes": ["market:read", "portfolio:read", "analytics:read"],
        "tools": ["get_price", "get_candles", "get_portfolio", "get_performance"],
    },
    {
        "id": "claude_agent",
        "label": "Claude agent",
        "description": "Read-only plus the ability to trigger a paper cycle.",
        "direction": "inbound",
        "scopes": ["market:read", "portfolio:read", "agent:read", "agent:write"],
        "tools": ["get_price", "get_candles", "get_portfolio", "run_paper_cycle"],
    },
    {
        "id": "hermes_agent",
        "label": "Hermes agent",
        "description": "Outbound: our agent calls a remote MCP server you host.",
        "direction": "outbound",
        "scopes": ["market:read", "analytics:read"],
        "tools": ["get_price", "get_candles"],
    },
    {
        "id": "monitoring",
        "label": "Monitoring / alerting",
        "description": "Read-only health, freshness and notification access.",
        "direction": "inbound",
        "scopes": ["market:read", "notifications:read", "analytics:read"],
        "tools": ["get_health", "get_freshness", "list_notifications"],
    },
    {
        "id": "full_admin",
        "label": "Full admin control (all in)",
        "description": (
            "Everything this account can do, for an agent that runs the platform "
            "end to end. Bounded by the role; no live trading, no fund movement."
        ),
        "direction": "inbound",
        "scopes": ["admin"],
        "tools": ["*"],
    },
]

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# --------------------------------------------------------------------------
# MCP servers
# --------------------------------------------------------------------------


@router.get("/mcp")
def list_mcp(
    user=Depends(require_permission("integrations:read")), db: Session = Depends(get_db)
) -> list[dict]:
    rows = db.scalars(
        select(McpServer).where(McpServer.user_id == user.id).order_by(McpServer.created_at.desc())
    )
    return [
        {
            "id": r.id,
            "slug": r.slug,
            "display_name": r.display_name,
            "description": r.description,
            "transport": r.transport,
            "endpoint_url": r.endpoint_url,
            "direction": r.direction,
            "auth_type": r.auth_type,
            # The reference name only - never the secret.
            "has_credential": bool(r.auth_secret_ref),
            "tools": r.tools or [],
            "enabled": r.enabled,
            "last_status": r.last_status,
            "last_checked_at": r.last_checked_at.isoformat() if r.last_checked_at else None,
            "last_error": r.last_error,
        }
        for r in rows
    ]


@router.get("/mcp/templates")
def mcp_templates(user=Depends(require_permission("integrations:read"))) -> list[dict]:
    return TEMPLATES


@router.post("/mcp", status_code=201)
def create_mcp(
    payload: dict,
    request: Request,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> dict:
    slug = str(payload.get("slug", "")).strip().lower()
    if not SLUG_RE.match(slug):
        raise HTTPException(
            status_code=422,
            detail="slug must be 2-63 chars of lowercase letters, digits, - or _",
        )
    if db.scalar(
        select(McpServer).where(McpServer.user_id == user.id, McpServer.slug == slug)
    ):
        raise HTTPException(status_code=409, detail=f"an MCP server named {slug} already exists")

    direction = str(payload.get("direction", "outbound"))
    if direction not in {"inbound", "outbound"}:
        raise HTTPException(status_code=422, detail="direction must be inbound or outbound")

    transport = str(payload.get("transport", "http"))
    if transport not in {"http", "sse", "stdio"}:
        raise HTTPException(status_code=422, detail="transport must be http, sse or stdio")

    endpoint = payload.get("endpoint_url")
    if direction == "outbound" and not endpoint:
        raise HTTPException(
            status_code=422, detail="an outbound server needs an endpoint_url to call"
        )

    row = McpServer(
        user_id=user.id,
        slug=slug,
        display_name=str(payload.get("display_name") or slug)[:120],
        description=payload.get("description"),
        transport=transport,
        endpoint_url=endpoint,
        direction=direction,
        auth_type=str(payload.get("auth_type", "none")),
        # A reference name, not the secret. The secret is set out of band.
        auth_secret_ref=payload.get("auth_secret_ref"),
        tools=[str(t) for t in (payload.get("tools") or [])][:64],
        enabled=bool(payload.get("enabled", True)),
    )
    db.add(row)
    record_audit(
        db,
        action="mcp.create",
        user_id=user.id,
        actor=user.email,
        resource_type="mcp_server",
        resource_id=row.id,
        ip_address=client_ip(request),
        detail={"slug": slug, "direction": direction, "transport": transport},
    )
    db.flush()
    return {"id": row.id, "slug": row.slug, "direction": row.direction}


@router.delete("/mcp/{server_id}", status_code=204, response_model=None)
def delete_mcp(
    server_id: str,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> None:
    row = db.scalar(
        select(McpServer).where(McpServer.id == server_id, McpServer.user_id == user.id)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="MCP server not found")
    db.delete(row)
    record_audit(
        db,
        action="mcp.delete",
        user_id=user.id,
        actor=user.email,
        resource_type="mcp_server",
        resource_id=server_id,
        detail={"slug": row.slug},
    )
    db.flush()


# --------------------------------------------------------------------------
# Personal / developer tokens
# --------------------------------------------------------------------------


@router.get("/tokens/scopes")
def token_scopes(user=Depends(require_permission("integrations:read"))) -> dict:
    """The scope catalogue, plus an explicit statement of what is excluded."""
    return {
        "scopes": SCOPES,
        # What a token can actually reach is the account's role permissions,
        # narrowed by the token's scopes. Shown so the UI can say plainly what
        # "full admin" grants this particular account.
        "account_role": user.role,
        "account_permissions": sorted(permissions_for(user.role)),
        "admin_grants": sorted(permissions_for(user.role)) if "admin" in SCOPE_IDS else [],
        "excluded": [
            "live trading",
            "order placement on an exchange",
            "withdrawals",
            "transfers",
            "exchange private keys",
        ],
        "note": (
            "No token can be issued with a scope that does not appear above. "
            "The 'admin' scope grants every permission the account's role holds "
            "and nothing beyond it - no token can place a live order or move funds."
        ),
    }


@router.get("/tokens")
def list_tokens(
    user=Depends(require_permission("integrations:read")), db: Session = Depends(get_db)
) -> list[dict]:
    rows = db.scalars(
        select(PersonalToken)
        .where(PersonalToken.user_id == user.id)
        .order_by(PersonalToken.created_at.desc())
    )
    now = datetime.now(timezone.utc)
    out = []
    for r in rows:
        expires = r.expires_at
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        out.append(
            {
                "id": r.id,
                "name": r.name,
                "kind": r.kind,
                "prefix": r.prefix,
                "scopes": r.scopes or [],
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
                "expires_at": expires.isoformat() if expires else None,
                "revoked": r.revoked_at is not None,
                "active": r.revoked_at is None and (expires is None or expires > now),
            }
        )
    return out


@router.post("/tokens", status_code=201)
def create_token(
    payload: dict,
    request: Request,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> dict:
    """Mint a token. The plaintext is returned **once** and never stored."""
    name = str(payload.get("name", "")).strip()
    if not name:
        raise HTTPException(status_code=422, detail="a token needs a name")

    kind = str(payload.get("kind", "personal"))
    if kind not in {"personal", "developer", "mcp"}:
        raise HTTPException(status_code=422, detail="kind must be personal, developer or mcp")

    requested = [str(s) for s in (payload.get("scopes") or [])]
    unknown = [s for s in requested if s not in SCOPE_IDS]
    if unknown:
        # Refuse rather than silently drop: a caller must know its token is
        # narrower than it asked for.
        raise HTTPException(
            status_code=422,
            detail=f"unknown scope(s): {', '.join(unknown)}. Allowed: {', '.join(sorted(SCOPE_IDS))}",
        )
    if not requested:
        raise HTTPException(status_code=422, detail="a token needs at least one scope")

    days = payload.get("expires_in_days")
    expires = None
    if days is not None:
        try:
            expires = datetime.now(timezone.utc) + timedelta(days=max(1, min(365, int(days))))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="expires_in_days must be a number") from exc

    prefix = f"ot_{kind[:3]}_"
    plaintext = prefix + secrets.token_urlsafe(32)
    row = PersonalToken(
        user_id=user.id,
        name=name[:120],
        kind=kind,
        prefix=prefix,
        token_hash=_hash(plaintext),
        scopes=requested,
        expires_at=expires,
    )
    db.add(row)
    record_audit(
        db,
        action="token.create",
        user_id=user.id,
        actor=user.email,
        resource_type="personal_token",
        resource_id=row.id,
        ip_address=client_ip(request),
        detail={"kind": kind, "scopes": requested},
    )
    db.flush()
    return {
        "id": row.id,
        "name": row.name,
        "kind": row.kind,
        "scopes": requested,
        "token": plaintext,
        "expires_at": expires.isoformat() if expires else None,
        "warning": "Copy this now. Only a hash is stored, so it cannot be shown again.",
    }


@router.delete("/tokens/{token_id}", status_code=204, response_model=None)
def revoke_token(
    token_id: str,
    user=Depends(require_permission("integrations:write")),
    db: Session = Depends(get_db),
) -> None:
    row = db.scalar(
        select(PersonalToken).where(
            PersonalToken.id == token_id, PersonalToken.user_id == user.id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="token not found")
    row.revoked_at = datetime.now(timezone.utc)
    record_audit(
        db,
        action="token.revoke",
        user_id=user.id,
        actor=user.email,
        resource_type="personal_token",
        resource_id=token_id,
        detail={"name": row.name},
    )
    db.flush()
