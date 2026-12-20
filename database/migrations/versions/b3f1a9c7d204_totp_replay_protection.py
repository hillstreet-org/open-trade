"""add users.totp_last_step for TOTP replay protection

Revision ID: b3f1a9c7d204
Revises: a9c3e7f10b52
Create Date: 2026-11-30

``mfa.py``'s module docstring promised that "a TOTP code that has already been
accepted for a user is refused for the rest of its time step, so a sniffed code
cannot be reused". Nothing implemented it: ``verify_second_factor`` called
``verify_totp`` and returned, and ``totp_step()`` -- whose docstring says it is
"used to refuse a replayed code" -- had no caller and no column to write to.

The result was that a valid 6-digit code stayed usable for its whole 30-second
step (and, because the verifier accepts a +/-1 window, for the neighbouring
steps too). A code captured by a shoulder-surf, a screen recording or a proxy
log could be replayed to mint a second session.

This adds ``users.totp_last_step``: the highest time-step already accepted for
the user. ``verify_second_factor`` now records the matched step and refuses any
code whose step is not strictly newer. The column is nullable, so existing rows
are unaffected and the first post-upgrade login simply records its step.
"""

from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3f1a9c7d204"
down_revision: Union[str, None] = "a9c3e7f10b52"
branch_labels: Union[str, None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    # ``batch_alter_table`` so this also runs on SQLite, which has no
    # ``ALTER TABLE ... ADD COLUMN`` through Alembic's plain op. The test suite
    # migrates a throwaway SQLite database to head, so the migration has to work
    # on both engines.
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("totp_last_step", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("totp_last_step")
