"""user profile: avatar column

Revision ID: d1a4f7c2b930
Revises: c9d52f7e4a18
Create Date: 2026-11-17 04:00:00.000000

Adds one nullable column to ``users`` so the account menu can show an avatar.
Purely additive: no table is dropped, no existing column is altered, no row is
touched. ``avatar_url`` holds either an https URL or a small ``data:image/...``
URI, so no object-storage bucket is required for the feature to work.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d1a4f7c2b930"
down_revision: Union[str, None] = "c9d52f7e4a18"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, col: str) -> bool:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return False
    return col in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has_column("users", "avatar_url"):
        with op.batch_alter_table("users", schema=None) as batch_op:
            batch_op.add_column(sa.Column("avatar_url", sa.Text(), nullable=True))


def downgrade() -> None:
    if _has_column("users", "avatar_url"):
        with op.batch_alter_table("users", schema=None) as batch_op:
            batch_op.drop_column("avatar_url")
