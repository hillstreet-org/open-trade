"""restore the ai_providers key columns lost to a partial pre-existing table

Revision ID: c4f8a1b6d920
Revises: a7e3d5f812c4
Create Date: 2026-11-17 16:10:00.000000

Why this exists
---------------
``b7c41e9a2d10`` creates ``ai_providers`` only when the table is absent::

    def _create_table(name, *args, **kwargs):
        if not _has_table(name):
            op.create_table(name, *args, **kwargs)

Production already had a *partial* ``ai_providers`` (created out-of-band by the
platform before the revision was stamped). The guard therefore skipped the
whole ``CREATE TABLE``, and four columns the ORM maps were never added:

    api_key_ciphertext, api_key_masked, api_key_fingerprint, revoked_at

The result was a silent, total failure of the provider feature: any
``SELECT`` of ``AIProvider`` raised ``UndefinedColumn``, so the Providers page
and the agent layer's provider registry could not load a single row. Nothing
logged it, because the failure only happened on first read.

This revision adds exactly those four columns, idempotently, and nothing else.
It is purely additive: no column is dropped, no row is touched, no constraint
is relaxed. ``api_key_ciphertext`` stays nullable because the supported design
is a *secret reference* (``api_key_secret_ref``) resolved at call time; the
ciphertext column exists for deployments that choose to store the key inline.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4f8a1b6d920"
down_revision: Union[str, None] = "a7e3d5f812c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

#: (name, type) pairs the ORM maps but a partial table may lack.
_MISSING_COLUMNS: tuple[tuple[str, sa.types.TypeEngine], ...] = (
    ("api_key_ciphertext", sa.Text()),
    ("api_key_masked", sa.String(length=64)),
    ("api_key_fingerprint", sa.String(length=32)),
    ("revoked_at", sa.DateTime(timezone=True)),
)


def _columns(table: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    present = _columns("ai_providers")
    if not present:
        # A fresh database gets the full table from b7c41e9a2d10; nothing to do.
        return

    for name, type_ in _MISSING_COLUMNS:
        if name in present:
            continue
        op.add_column("ai_providers", sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    present = _columns("ai_providers")
    for name, _type in reversed(_MISSING_COLUMNS):
        if name in present:
            op.drop_column("ai_providers", name)
