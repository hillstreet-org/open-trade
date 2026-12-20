"""login activity

Purely additive: one new table, no change to any existing table or row.

Revision ID: a7e3d5f812c4
Revises: f4a7c2e91b03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a7e3d5f812c4"
down_revision = "f4a7c2e91b03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "login_activity",
        sa.Column("id", sa.String(40), primary_key=True),
        # Nullable: a failed attempt for an unknown email still gets recorded.
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False, server_default="success"),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("user_agent", sa.String(512), nullable=True),
        sa.Column("device", sa.String(48), nullable=False, server_default="Unknown"),
        sa.Column("browser", sa.String(48), nullable=False, server_default="Unknown"),
        sa.Column("location", sa.String(120), nullable=True),
        # A truncated hash of the refresh token, never the token.
        sa.Column("session_fingerprint", sa.String(32), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_login_activity_user_id", "login_activity", ["user_id"])
    op.create_index("ix_login_activity_email", "login_activity", ["email"])
    op.create_index(
        "ix_login_activity_user_created", "login_activity", ["user_id", "created_at"]
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        has_jwt = bind.execute(sa.text("SELECT to_regprocedure('auth.jwt()')")).scalar()
        if has_jwt:
            op.execute("ALTER TABLE login_activity ENABLE ROW LEVEL SECURITY")
            op.execute("ALTER TABLE login_activity FORCE ROW LEVEL SECURITY")
            op.execute(
                """
                CREATE POLICY login_activity_tenant_isolation ON login_activity
                USING (user_id = (auth.jwt() ->> 'sub'))
                WITH CHECK (user_id = (auth.jwt() ->> 'sub'))
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        has_jwt = bind.execute(sa.text("SELECT to_regprocedure('auth.jwt()')")).scalar()
        if has_jwt:
            op.execute(
                "DROP POLICY IF EXISTS login_activity_tenant_isolation ON login_activity"
            )
    op.drop_index("ix_login_activity_user_created", table_name="login_activity")
    op.drop_index("ix_login_activity_email", table_name="login_activity")
    op.drop_index("ix_login_activity_user_id", table_name="login_activity")
    op.drop_table("login_activity")
