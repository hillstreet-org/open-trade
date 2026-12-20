"""AI provider failover endpoints.

``GET  /ai-providers/chain``        the ordered fallback chain, with cooldown state
``POST /ai-providers/chain/reset``  clear cooldowns so the next call retries now
``POST /ai-providers/chain/test``   run one real completion through the chain

The chain is read-only with respect to credentials: it never returns a key and
never rotates one. ``test`` sends a fixed, harmless prompt so an operator can
see which provider actually answers, and the attempt log shows every provider
and model that was tried before the successful one.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..security import require_permission
from ..services import ai_failover

router = APIRouter(prefix="/ai-providers/chain", tags=["ai-providers"])


@router.get("")
def chain(
    user=Depends(require_permission("integrations:read")), db: Session = Depends(get_db)
) -> dict:
    entries = ai_failover.chain_status(db, user.id)
    return {
        "chain": entries,
        "count": len(entries),
        "max_attempts": ai_failover.MAX_ATTEMPTS,
        "cooldown_seconds": ai_failover.DEFAULT_COOLDOWN_SECONDS,
    }


@router.post("/reset")
def reset(user=Depends(require_permission("integrations:write"))) -> dict:
    ai_failover.reset_cooldowns()
    return {"ok": True, "cooldowns_cleared": True}


@router.post("/test")
async def test_chain(
    user=Depends(require_permission("integrations:write")), db: Session = Depends(get_db)
) -> dict:
    result = await ai_failover.chat_completion(
        db,
        user.id,
        [
            {
                "role": "user",
                "content": "Reply with the single word: ok",
            }
        ],
        max_tokens=16,
        temperature=0.0,
    )
    return result.to_dict()
