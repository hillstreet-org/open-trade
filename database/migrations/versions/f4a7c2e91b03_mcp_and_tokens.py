"""custom mcp servers and personal tokens

Purely additive: two new tables, no change to any existing table or row.

Revision ID: f4a7c2e91b03
Revises: e2b8c4d1f607
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f4a7c2e91b03"
down_revision = "e2b8c4d1f607"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mcp_servers",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("slug", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("transport", sa.String(16), nullable=False, server_default="http"),
        sa.Column("endpoint_url", sa.String(512), nullable=True),
        sa.Column("direction", sa.String(16), nullable=False, server_default="outbound"),
        sa.Column("auth_type", sa.String(24), nullable=False, server_default="none"),
        # A reference name, never the secret itself.
        sa.Column("auth_secret_ref", sa.String(128), nullable=True),
        sa.Column("tools", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(24), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "slug", name="uq_mcp_user_slug"),
    )
    op.create_index("ix_mcp_servers_user_id", "mcp_servers", ["user_id"])

    op.create_table(
        "personal_tokens",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False, server_default="personal"),
        sa.Column("prefix", sa.String(16), nullable=False),
        # SHA-256 of the plaintext. The plaintext is never stored.
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("scopes", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_personal_tokens_user_id", "personal_tokens", ["user_id"])

    # Tenant isolation, matching the rest of the schema. Guarded because SQLite
    # (used by the test suite) has no RLS and no auth.jwt().
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        has_jwt = bind.execute(sa.text("SELECT to_regprocedure('auth.jwt()')")).scalar()
        if has_jwt:
            for table in ("mcp_servers", "personal_tokens"):
                op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
                op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
                op.execute(
                    f"""
                    CREATE POLICY {table}_tenant_isolation ON {table}
                    USING (user_id = (auth.jwt() ->> 'sub'))
                    WITH CHECK (user_id = (auth.jwt() ->> 'sub'))
                    """
                )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        has_jwt = bind.execute(sa.text("SELECT to_regprocedure('auth.jwt()')")).scalar()
        if has_jwt:
            for table in ("mcp_servers", "personal_tokens"):
                op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
    op.drop_index("ix_personal_tokens_user_id", table_name="personal_tokens")
    op.drop_table("personal_tokens")
    op.drop_index("ix_mcp_servers_user_id", table_name="mcp_servers")
    op.drop_table("mcp_servers")
