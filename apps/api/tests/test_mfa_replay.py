"""Regression tests for TOTP replay protection (DEF-6).

``mfa.py``'s module docstring promised that "a TOTP code that has already been
accepted for a user is refused for the rest of its time step, so a sniffed code
cannot be reused". Nothing implemented it: ``verify_second_factor`` called
``verify_totp`` and returned, and ``totp_step()`` -- whose docstring says it is
"used to refuse a replayed code" -- had no caller and no column to write to.

So a valid 6-digit code stayed usable for its whole 30-second step (and, because
the verifier accepts a +/-1 window, for the neighbouring steps too). A code
captured by a shoulder-surf, a screen recording or a proxy log could be replayed
to mint a second session.

These tests use their own throwaway SQLite database so they do not depend on the
shared ``db_engine`` fixture.
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="open-trade-mfa-replay-"))
os.environ.setdefault("OPEN_TRADE_ENVIRONMENT", "test")
os.environ["OPEN_TRADE_DATABASE_URL"] = f"sqlite+pysqlite:///{_TMP / 'mfa.db'}"
os.environ["OPEN_TRADE_STATE_DIR"] = str(_TMP / "state")
os.environ["OPEN_TRADE_JWT_SECRET"] = "test-secret-not-a-production-value-0123456789"
os.environ["OPEN_TRADE_LOG_LEVEL"] = "WARNING"


@pytest.fixture()
def db():
    from app import models  # noqa: F401 - register mappers
    from app.db import Base, SessionLocal, engine

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def _user(db, uid: str, email: str):
    from app.models import User
    from app.security import hash_password

    user = User(
        id=uid,
        email=email,
        display_name="T",
        password_hash=hash_password("reg-password-1"),
        role="trader",
    )
    db.add(user)
    db.flush()
    return user


def test_totp_code_cannot_be_replayed(db):
    """The same TOTP code must not be accepted twice."""
    from app import mfa

    user = _user(db, "u_replay", "replay@reg.local")
    secret, _ = mfa.begin_enrollment(db, user)
    code = mfa.totp_at(secret)

    ok, method = mfa.verify_second_factor(db, user, code)
    assert ok is True and method == "totp"

    ok2, method2 = mfa.verify_second_factor(db, user, code)
    assert ok2 is False, "the same TOTP code was accepted a second time"
    assert method2 == "replay"

    ok3, _ = mfa.verify_second_factor(db, user, code)
    assert ok3 is False, "the same TOTP code was accepted a third time"


def test_a_newer_step_is_still_accepted(db, monkeypatch):
    """Replay protection must not lock a user out of the next code."""
    from app import mfa

    frozen = {"now": datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)}

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001, ANN206
            return frozen["now"]

    monkeypatch.setattr(mfa, "datetime", _FrozenDatetime)

    user = _user(db, "u_next", "nextstep@reg.local")
    secret, _ = mfa.begin_enrollment(db, user)

    first = mfa.totp_at(secret)
    ok, _ = mfa.verify_second_factor(db, user, first)
    assert ok is True

    # Advance the clock two steps: a different code, and it must still work.
    frozen["now"] = frozen["now"] + timedelta(seconds=mfa.settings.totp_interval_seconds * 2)
    second = mfa.totp_at(secret)
    assert second != first
    ok2, method2 = mfa.verify_second_factor(db, user, second)
    assert ok2 is True and method2 == "totp"


def test_re_enrollment_clears_the_recorded_step(db):
    """A fresh secret must not inherit the old secret's consumed step."""
    from app import mfa

    user = _user(db, "u_reenroll", "reenroll@reg.local")
    secret, _ = mfa.begin_enrollment(db, user)
    code = mfa.totp_at(secret)
    ok, _ = mfa.verify_second_factor(db, user, code)
    assert ok is True
    assert user.totp_last_step is not None

    # Re-enroll: a new secret, and the recorded step is cleared.
    secret2, _ = mfa.begin_enrollment(db, user)
    assert user.totp_last_step is None
    code2 = mfa.totp_at(secret2)
    ok2, method2 = mfa.verify_second_factor(db, user, code2)
    assert ok2 is True and method2 == "totp"


def test_recovery_codes_are_still_single_use(db):
    """The TOTP change must not disturb recovery-code behaviour."""
    from app import mfa

    user = _user(db, "u_recovery", "recovery@reg.local")
    secret, _ = mfa.begin_enrollment(db, user)
    codes = mfa.complete_enrollment(db, user, mfa.totp_at(secret))
    assert len(codes) == mfa.settings.recovery_code_count

    ok, method = mfa.verify_second_factor(db, user, codes[0])
    assert ok is True and method == "recovery"

    ok2, _ = mfa.verify_second_factor(db, user, codes[0])
    assert ok2 is False, "a recovery code was accepted twice"
