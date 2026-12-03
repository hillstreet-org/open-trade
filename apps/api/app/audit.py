"""Hash-chained audit logging.

Every security-relevant action appends a row whose ``hash`` covers the previous
row's hash plus a canonical serialisation of this row. ``verify_chain`` walks
the table and reports the first break, so a deleted or edited row is provable
rather than merely suspected.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import AuditLog

logger = logging.getLogger(__name__)

GENESIS_HASH = "0" * 64


def _canonical_ts(value: datetime | None) -> str:
    """Canonical UTC timestamp string used *inside the hash*.

    The hash must be computed over a value that survives a round trip through
    the database. SQLite stores no timezone, so a tz-aware ``+00:00`` ISO string
    written at insert time comes back tz-naive and never matches. We therefore
    hash a fixed, naive-UTC, microsecond-precision representation, and verify
    over the same representation.
    """
    if value is None:
        return ""
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.isoformat(timespec="microseconds")


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _compute_hash(prev_hash: str, payload: dict[str, Any]) -> str:
    return hashlib.sha256((prev_hash + _canonical(payload)).encode()).hexdigest()


def _payload_for(
    *,
    seq: int,
    user_id: str | None,
    actor: str,
    action: str,
    resource_type: str,
    resource_id: str | None,
    outcome: str,
    detail: dict[str, Any] | None,
    created_at: datetime | None,
) -> dict[str, Any]:
    """The exact dict that is hashed. One definition, used by write and verify."""
    return {
        "seq": seq,
        "user_id": user_id,
        "actor": actor,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "outcome": outcome,
        "detail": detail or {},
        "created_at": _canonical_ts(created_at),
    }


def record_audit(
    db: Session,
    *,
    action: str,
    user_id: str | None = None,
    actor: str = "system",
    resource_type: str = "",
    resource_id: str | None = None,
    outcome: str = "success",
    ip_address: str | None = None,
    user_agent: str | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    """Append one audit row, chaining it to the previous one."""
    last = db.scalar(select(AuditLog).order_by(AuditLog.seq.desc()).limit(1))
    prev_hash = last.hash if last is not None else GENESIS_HASH
    seq = (last.seq + 1) if last is not None else 1

    created_at = datetime.now(timezone.utc)
    payload = _payload_for(
        seq=seq,
        user_id=user_id,
        actor=actor,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        detail=detail,
        created_at=created_at,
    )
    row = AuditLog(
        seq=seq,
        user_id=user_id,
        actor=actor,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        ip_address=ip_address,
        user_agent=(user_agent or "")[:255] or None,
        detail=detail or {},
        created_at=created_at,
        prev_hash=prev_hash,
        hash=_compute_hash(prev_hash, payload),
    )
    db.add(row)
    db.flush()
    return row


<<<<<<< HEAD
def verify_chain(db: Session, *, page_size: int = 1_000) -> dict[str, Any]:
    """Walk the **whole** chain and report the first inconsistency.

    The scan is keyset-paginated on ``seq`` rather than capped with a single
    ``LIMIT``. A cap made the control unable to fail: with more rows than the
    cap, everything past it was never read, yet the function still returned
    ``{"valid": True, "message": "chain intact"}``. A row edited or deleted
    beyond the boundary was therefore invisible to ``GET /audit/verify``.

    ``page_size`` only bounds how many rows are held in memory at once; it is
    not a limit on how much of the chain is verified. If the scan ever stops
    before the end of the table, the result is reported as invalid rather than
    as an intact chain, so a truncated scan can never read as an all-clear.
    """
    if page_size < 1:
        raise ValueError("page_size must be at least 1")

    expected_prev = GENESIS_HASH
    checked = 0
    last_seq = 0

    while True:
        rows = list(
            db.scalars(
                select(AuditLog)
                .where(AuditLog.seq > last_seq)
                .order_by(AuditLog.seq.asc())
                .limit(page_size)
            )
        )
        if not rows:
            break

        for row in rows:
            if row.prev_hash != expected_prev:
                return {
                    "valid": False,
                    "checked": checked + 1,
                    "broken_at": row.seq,
                    "message": f"prev_hash mismatch at seq {row.seq}",
                }
            payload = _payload_for(
                seq=row.seq,
                user_id=row.user_id,
                actor=row.actor,
                action=row.action,
                resource_type=row.resource_type,
                resource_id=row.resource_id,
                outcome=row.outcome,
                detail=row.detail,
                created_at=row.created_at,
            )
            if _compute_hash(row.prev_hash, payload) != row.hash:
                return {
                    "valid": False,
                    "checked": checked + 1,
                    "broken_at": row.seq,
                    "message": f"hash mismatch at seq {row.seq} (row was modified)",
                }
            expected_prev = row.hash
            checked += 1

        last_seq = rows[-1].seq

    if checked == 0:
        return {"valid": True, "checked": 0, "broken_at": None, "message": "empty chain"}

    # The chain is only intact if the last row we verified is the last row in
    # the table. Anything else means the scan stopped early, which must not be
    # reported as a pass.
    tail_seq = db.scalar(select(func.max(AuditLog.seq)))
    if tail_seq is not None and tail_seq != last_seq:
        return {
            "valid": False,
            "checked": checked,
            "broken_at": last_seq + 1,
            "message": (
                f"scan stopped at seq {last_seq} but the chain continues to {tail_seq}; "
                "the chain was not fully verified"
            ),
        }

    return {"valid": True, "checked": checked, "broken_at": None, "message": "chain intact"}
=======
def verify_chain(db: Session, *, limit: int = 10_000) -> dict[str, Any]:
    """Walk the chain and report the first inconsistency."""
    rows = list(db.scalars(select(AuditLog).order_by(AuditLog.seq.asc()).limit(limit)))
    if not rows:
        return {"valid": True, "checked": 0, "broken_at": None, "message": "empty chain"}

    expected_prev = GENESIS_HASH
    for row in rows:
        if row.prev_hash != expected_prev:
            return {
                "valid": False,
                "checked": len(rows),
                "broken_at": row.seq,
                "message": f"prev_hash mismatch at seq {row.seq}",
            }
        payload = _payload_for(
            seq=row.seq,
            user_id=row.user_id,
            actor=row.actor,
            action=row.action,
            resource_type=row.resource_type,
            resource_id=row.resource_id,
            outcome=row.outcome,
            detail=row.detail,
            created_at=row.created_at,
        )
        if _compute_hash(row.prev_hash, payload) != row.hash:
            return {
                "valid": False,
                "checked": len(rows),
                "broken_at": row.seq,
                "message": f"hash mismatch at seq {row.seq} (row was modified)",
            }
        expected_prev = row.hash

    return {"valid": True, "checked": len(rows), "broken_at": None, "message": "chain intact"}
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)


def audit_count(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(AuditLog)) or 0)
