"""widen audit_logs.outcome so MFA outcomes fit

Revision ID: a9c3e7f10b52
Revises: c4f8a1b6d920
Create Date: 2026-11-17

``audit_logs.outcome`` was ``varchar(16)``. The login path writes
``"mfa_enrollment_required"`` -- 23 characters -- so every sign-in to an
account with ``mfa_required`` set raised

    psycopg.errors.StringDataRightTruncation: value too long for type
    character varying(16)

inside ``record_audit``, which surfaced to the caller as a bare HTTP 500.
The account could not sign in at all, and the failure was invisible in the
audit log because the insert that would have recorded it was the thing that
failed.

Widening the column is the correct fix: the value is meaningful and is what
the UI branches on to show "enroll an authenticator app". Truncating it to
fit would have silently turned a distinct state into a different one.

``login_activity.outcome`` is already ``varchar(24)`` and needs no change.
"""

from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "a9c3e7f10b52"
down_revision: Union[str, None] = "c4f8a1b6d920"
branch_labels: Union[str, None] = None
depends_on: Union[str, None] = None

# 32 leaves room for the longest current value (23) plus future outcomes
# without another migration for every new one.
_NEW_LENGTH = 32
_OLD_LENGTH = 16


def upgrade() -> None:
    # ``batch_alter_table`` so this also runs on SQLite, which has no
    # ``ALTER COLUMN ... TYPE``. The test suite migrates a throwaway SQLite
    # database to head, and a plain alter_column would fail there with
    # "near ALTER: syntax error" -- the migration has to work on both.
    with op.batch_alter_table("audit_logs") as batch:
        batch.alter_column(
            "outcome",
            existing_type=sa.String(length=_OLD_LENGTH),
            type_=sa.String(length=_NEW_LENGTH),
            existing_nullable=False,
            existing_server_default=None,
        )


def downgrade() -> None:
    # Narrowing back can only succeed if no row holds a longer value. Fail
    # loudly rather than let the database truncate audit history.
    conn = op.get_bind()
    too_long = conn.execute(
        sa.text("SELECT count(*) FROM audit_logs WHERE length(outcome) > :n"),
        {"n": _OLD_LENGTH},
    ).scalar_one()
    if too_long:
        raise RuntimeError(
            f"cannot downgrade: {too_long} audit_logs row(s) hold an outcome "
            f"longer than {_OLD_LENGTH} characters"
        )
    with op.batch_alter_table("audit_logs") as batch:
        batch.alter_column(
            "outcome",
            existing_type=sa.String(length=_NEW_LENGTH),
            type_=sa.String(length=_OLD_LENGTH),
            existing_nullable=False,
            existing_server_default=None,
        )
