"""The inbound MCP endpoint an external agent connects to.

An external agent (a ChatGPT plugin, a Claude agent, a Hermes agent) reaches the
platform here:

    POST /api/v1/mcp/{slug}
    Authorization: Bearer ot_per_...

The body is a JSON-RPC 2.0 request - ``initialize``, ``tools/list``,
``tools/call`` or ``ping`` - and the response is the matching JSON-RPC reply.
Authentication is the same personal token the dashboard mints, so an external
agent is held to exactly the authority of the account that issued the token.

Why a separate router from ``/integrations``
--------------------------------------------
``/integrations`` is the *management* surface: it needs a dashboard session and
the ``integrations:*`` permissions. This router is the *runtime* surface: it is
called by a machine, on a per-server slug, and it must be reachable with nothing
but a token. Keeping them apart means the management routes can never be reached
by an agent token, and the runtime route can never be reached without one.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import McpServer
from ..security import (
    CurrentUser,
    _scopes_for_request,
    effective_permissions,
    looks_like_personal_token,
)
from ..services import mcp_gateway

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/mcp", tags=["mcp"])


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return None


@router.get("/{slug}")
def describe(
    slug: str,
    request: Request,
    user: CurrentUser,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """A human-readable description of the server, for a connector UI.

    Some MCP clients probe with a GET before they POST. Answering here means a
    client that does so sees a real server rather than a 405.
    """
    row = _server_for(db, user.id, slug)
    return {
        "name": row.display_name or row.slug,
        "slug": row.slug,
        "protocolVersion": mcp_gateway.PROTOCOL_VERSION,
        "transport": row.transport,
        "direction": row.direction,
        "tools": [t["name"] for t in mcp_gateway.tool_catalogue()],
        "note": (
            "Paper trading only. No tool can place a live order, move funds or "
            "reach an exchange private key."
        ),
    }


@router.post("/{slug}")
async def jsonrpc(
    slug: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The MCP JSON-RPC endpoint.

    ``user`` is resolved from the bearer token by the shared auth dependency, so
    an invalid, revoked or expired token is refused before any tool runs.
    """
    raw = _bearer(request)
    if not raw or not looks_like_personal_token(raw):
        # A dashboard JWT is not accepted here: this surface is for agents, and
        # an agent must present a token whose scopes we can narrow.
        raise HTTPException(
            status_code=401,
            detail="this endpoint requires a personal/developer token (ot_per_/ot_dev_/ot_mcp_)",
        )

    row = _server_for(db, user.id, slug)
    if not row.enabled:
        raise HTTPException(status_code=403, detail=f"MCP server {slug!r} is disabled")

    scopes = _scopes_for_request(db, raw)
    granted = effective_permissions(user, scopes)

    response = await mcp_gateway.handle_jsonrpc(
        payload,
        db=db,
        user=user,
        granted=granted,
        server_name=row.display_name or row.slug,
    )

    # Record the outcome on the server row so the Integrations page can show a
    # real "last checked" instead of a permanent "never".
    from datetime import datetime, timezone

    row.last_checked_at = datetime.now(timezone.utc)
    if "error" in response:
        row.last_status = "error"
        row.last_error = str(response["error"].get("message"))[:500]
    else:
        row.last_status = "ok"
        row.last_error = None
    db.flush()

    return response


def _server_for(db: Session, user_id: str, slug: str) -> McpServer:
    row = db.scalar(
        select(McpServer).where(McpServer.user_id == user_id, McpServer.slug == slug)
    )
    if row is None:
        raise HTTPException(status_code=404, detail=f"no MCP server named {slug!r}")
    if row.direction != "inbound":
        raise HTTPException(
            status_code=400,
            detail=f"MCP server {slug!r} is outbound; it is called by us, not by you",
        )
    return row
