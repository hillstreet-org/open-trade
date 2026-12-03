"""The audit chain verifier must scan the whole chain, not its first page.

``verify_chain`` is the tamper-evidence control behind ``GET /audit/verify``.
It walked at most ``limit`` rows (default 10,000) and then reported
``{"valid": True, "message": "chain intact"}`` regardless of how many rows the
table actually held. A row edited or deleted past that boundary was never
looked at, and the endpoint still returned an all-clear.

These tests pin the two properties that make the control real:

* a tampered row beyond the first page is detected;
* a truncated scan is never reported as an intact chain.
"""

from __future__ import annotations

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.audit import GENESIS_HASH, record_audit, verify_chain
from app.models import AuditLog


def _session() -> Session:
    engine = create_engine("sqlite://")
    AuditLog.__table__.create(engine)
    return sessionmaker(bind=engine)()


def _seed(db: Session, count: int) -> None:
    for i in range(count):
        record_audit(
            db,
            action=f"test.action.{i}",
            user_id="u1",
            actor="pytest",
            resource_type="account",
            resource_id="acct-1",
            detail={"i": i},
        )
    db.commit()


def test_tampered_row_beyond_the_first_page_is_detected():
    """A row edited past the old 10,000-row window must break the chain."""
    db = _session()
    _seed(db, 10_050)

    # Edit a row that sits beyond the default page size.
    victim = db.scalar(select(AuditLog).where(AuditLog.seq == 10_020))
    assert victim is not None
    victim.action = "test.action.tampered"
    db.commit()

    result = verify_chain(db)

    assert result["valid"] is False, (
        "a row modified past the first page was reported as an intact chain"
    )
    assert result["broken_at"] == 10_020


def test_deleted_row_beyond_the_first_page_is_detected():
    """Deleting a row past the old window must break the chain."""
    db = _session()
    _seed(db, 10_050)

    victim = db.scalar(select(AuditLog).where(AuditLog.seq == 10_030))
    assert victim is not None
    db.delete(victim)
    db.commit()

    result = verify_chain(db)

    assert result["valid"] is False, (
        "a row deleted past the first page was reported as an intact chain"
    )
    assert result["broken_at"] == 10_031


def test_intact_chain_reports_every_row_checked():
    """A clean chain must report the true row count, not a page size."""
    db = _session()
    _seed(db, 10_050)

    result = verify_chain(db)

    assert result["valid"] is True
    assert result["checked"] == 10_050, (
        f"only {result['checked']} of 10050 rows were verified"
    )


def test_small_chain_still_verifies():
    """The ordinary case must keep working."""
    db = _session()
    _seed(db, 5)

    result = verify_chain(db)

    assert result["valid"] is True
    assert result["checked"] == 5
    assert result["broken_at"] is None


def test_empty_chain_is_valid():
    db = _session()
    result = verify_chain(db)
    assert result["valid"] is True
    assert result["checked"] == 0


def test_genesis_anchor_is_still_enforced():
    """Deleting the first row must still be caught."""
    db = _session()
    _seed(db, 3)

    first = db.scalar(select(AuditLog).where(AuditLog.seq == 1))
    assert first is not None
    assert first.prev_hash == GENESIS_HASH
    db.delete(first)
    db.commit()

    result = verify_chain(db)

    assert result["valid"] is False
    assert result["broken_at"] == 2
