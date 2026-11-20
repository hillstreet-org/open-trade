"""Tool & plugin contracts, wired to the Integrations connectors.

``GET  /tools``                 every contract, with its connector and effect
``GET  /tools/denylist``        the hard live-trading denylist, for the UI
``POST /tools/validate``        validate a proposed call against its contract

There is deliberately no ``POST /tools/call`` here: execution stays behind the
MCP gateway and the agent tool gateway, both of which already enforce the same
denylist. This router is the *contract* surface - what a tool is allowed to be -
so the Integrations page can show it and a client can check a call before it is
dispatched.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..security import require_permission
from ..services import tool_contracts

router = APIRouter(prefix="/tools", tags=["tools"])


class ValidateRequest(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


@router.get("")
def list_tools(user=Depends(require_permission("integrations:read"))) -> dict:
    contracts = tool_contracts.all_contracts()
    return {
        "tools": contracts,
        "count": len(contracts),
        "effects": sorted(tool_contracts.ALLOWED_EFFECTS),
    }


@router.get("/denylist")
def denylist(user=Depends(require_permission("integrations:read"))) -> dict:
    return {
        "denylist": list(tool_contracts.LIVE_TRADING_DENYLIST),
        "enforced": True,
        "note": (
            "These capabilities are refused at contract registration and at call "
            "validation. Open Trade is paper-trading only."
        ),
    }


@router.post("/validate")
def validate(
    payload: ValidateRequest, user=Depends(require_permission("integrations:read"))
) -> dict:
    return tool_contracts.validate_call(payload.name, payload.arguments)
