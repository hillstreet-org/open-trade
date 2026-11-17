"""Enable row-level security on the tenant tables that were missing it.

Revision ID: e2b8c4d1f607
Revises: d1a4f7c2b930
Create Date: 2026-11-17

Nine tables in ``open_trade`` carry a ``user_id`` column but were created
without RLS: the six agent-layer tables, the two auto-invest tables and
``earn_snapshots``. Every other tenant table in the schema is protected, so
these were an inconsistency rather than a deliberate design — a query running
as the ``authenticated`` role could read another tenant's rows.

This migration is additive and non-destructive: it enables RLS, forces it, and
adds the same four ``*_own`` policies the rest of the schema uses. No table is
dropped, no row is touched, no column changes.

It follows the guard established by ``c9d52f7e4a18``: the policies depend on
``open_trade.current_user_id()`` and ``open_trade.is_admin()``, which are built
on ``auth.jwt()`` — a function the InsForge platform provides, not this
migration chain. On a database without it (a bare SQLite test instance, or a
plain Postgres built from this chain alone) the policies cannot be created, so
the whole block is skipped rather than failing the migration. Production always
has the schema, so the policies are always installed there.

``oauth_authorization_requests`` is deliberately left alone: it is keyed by
``state`` and ``link_user_id``, is consumed by the unauthenticated OAuth
callback before a session exists, and holds only a short-lived encrypted
PKCE verifier. Adding a ``current_user_id()`` policy there would break the
callback. It is excluded explicitly rather than by omission.
"""

from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "e2b8c4d1f607"
down_revision: Union[str, None] = "d1a4f7c2b930"
branch_labels: Union[str, None] = None
depends_on: Union[str, None] = None

SCHEMA = "open_trade"

# Tables that carry user_id and must be tenant-scoped.
TENANT_TABLES = (
    "agent_improvement_findings",
    "agent_knowledge_documents",
    "agent_memory_entries",
    "agent_skills",
    "agent_tool_invocations",
    "agent_tool_registry",
    "auto_invest_executions",
    "auto_invest_plans",
    "earn_snapshots",
)

OWNER_PREDICATE = (
    "((user_id)::text = (open_trade.current_user_id())::text) OR open_trade.is_admin()"
)


def _rls_supported() -> bool:
    """True only where the InsForge auth helpers exist.

    The policies call ``open_trade.current_user_id()`` and
    ``open_trade.is_admin()``, which are built on ``auth.jwt()`` — a function
    the InsForge platform supplies, not this migration chain. On a database
    without it (a bare SQLite test instance, or a plain Postgres built from
    this chain alone) the policies cannot be created, so the block is skipped
    rather than failing the migration. Production always has the schema, so
    the policies are always installed there.

    ``to_regprocedure`` is Postgres-only, which also rules out SQLite.
    """
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return False
    return bool(
        bind.execute(sa.text("SELECT to_regprocedure('auth.jwt()') IS NOT NULL")).scalar()
    )


def upgrade() -> None:
    if not _rls_supported():
        return

    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {SCHEMA}.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {SCHEMA}.{table} FORCE ROW LEVEL SECURITY")

        for cmd, suffix in (
            ("SELECT", "select"),
            ("INSERT", "insert"),
            ("UPDATE", "update"),
            ("DELETE", "delete"),
        ):
            name = f"{table}_{suffix}_own"
            # Idempotent: a re-run must not fail on an existing policy.
            op.execute(f"DROP POLICY IF EXISTS {name} ON {SCHEMA}.{table}")
            if cmd == "INSERT":
                # INSERT has no USING clause; the row being written must belong
                # to the caller.
                op.execute(
                    f"CREATE POLICY {name} ON {SCHEMA}.{table} "
                    f"FOR INSERT WITH CHECK ({OWNER_PREDICATE})"
                )
            else:
                op.execute(
                    f"CREATE POLICY {name} ON {SCHEMA}.{table} "
                    f"FOR {cmd} USING ({OWNER_PREDICATE})"
                )


def downgrade() -> None:
    if not _rls_supported():
        return

    for table in TENANT_TABLES:
        for suffix in ("select", "insert", "update", "delete"):
            op.execute(
                f"DROP POLICY IF EXISTS {table}_{suffix}_own ON {SCHEMA}.{table}"
            )
        op.execute(f"ALTER TABLE {SCHEMA}.{table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {SCHEMA}.{table} DISABLE ROW LEVEL SECURITY")
