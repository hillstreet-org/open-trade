"""ai providers, oauth, mfa, invites, earn analytics

Revision ID: b7c41e9a2d10
Revises: 85abc65d2f29
Create Date: 2026-11-17 08:00:00.000000

Adds the tables and columns the five new features need. Every statement is
additive: no existing table is dropped, no existing column is altered in a way
that could lose data, and no live-trading column is introduced.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7c41e9a2d10"
down_revision: Union[str, None] = "85abc65d2f29"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # -- users: MFA + OAuth flags -----------------------------------------
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("totp_secret_ref", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("totp_secret_ciphertext", sa.Text(), nullable=True))
        batch_op.add_column(
            sa.Column("totp_enrolled_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column("mfa_required", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(
            sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column("oauth_linked", sa.Boolean(), nullable=False, server_default=sa.false())
        )

    # -- recovery codes ----------------------------------------------------
    op.create_table(
        "user_recovery_codes",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("user_id", sa.String(length=40), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_user_recovery_codes_user_id", "user_recovery_codes", ["user_id"])
    op.create_index("ix_user_recovery_codes_code_hash", "user_recovery_codes", ["code_hash"])
    op.create_index("ix_recovery_user_used", "user_recovery_codes", ["user_id", "used_at"])

    # -- invites -----------------------------------------------------------
    op.create_table(
        "user_invites",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("user_id", sa.String(length=40), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_user_invites_user_id", "user_invites", ["user_id"])
    op.create_index("ix_user_invites_email", "user_invites", ["email"])
    op.create_index("ix_user_invites_token_hash", "user_invites", ["token_hash"])
    op.create_index("ix_invites_email_purpose", "user_invites", ["email", "purpose"])

    # -- oauth identities --------------------------------------------------
    op.create_table(
        "user_oauth_identities",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("user_id", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_account_id", sa.String(length=191), nullable=False),
        sa.Column("provider_email", sa.String(length=255), nullable=True),
        sa.Column("token_secret_ref", sa.String(length=120), nullable=True),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider", "provider_account_id", name="uq_oauth_provider_account"
        ),
    )
    op.create_index("ix_user_oauth_identities_user_id", "user_oauth_identities", ["user_id"])
    op.create_index("ix_user_oauth_identities_provider", "user_oauth_identities", ["provider"])

    # -- pending PKCE authorization requests -------------------------------
    op.create_table(
        "oauth_authorization_requests",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("state", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("code_verifier_ciphertext", sa.Text(), nullable=False),
        sa.Column("redirect_uri", sa.String(length=255), nullable=False),
        sa.Column("link_user_id", sa.String(length=40), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("state"),
    )
    op.create_index(
        "ix_oauth_authorization_requests_state", "oauth_authorization_requests", ["state"]
    )

    # -- ai providers ------------------------------------------------------
    op.create_table(
        "ai_providers",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("api_key_secret_ref", sa.String(length=120), nullable=True),
        sa.Column("api_key_ciphertext", sa.Text(), nullable=True),
        sa.Column("api_key_masked", sa.String(length=64), nullable=True),
        sa.Column("api_key_fingerprint", sa.String(length=32), nullable=True),
        sa.Column("model_list", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_ok", sa.Boolean(), nullable=True),
        sa.Column("last_test_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "provider", "display_name", name="uq_provider_user_name"
        ),
    )
    op.create_index("ix_ai_providers_user_id", "ai_providers", ["user_id"])
    op.create_index("ix_ai_providers_provider", "ai_providers", ["provider"])

    # -- read-only earn analytics -----------------------------------------
    op.create_table(
        "earn_snapshots",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("user_id", sa.String(length=40), nullable=False),
        sa.Column("product", sa.String(length=48), nullable=False),
        sa.Column("asset", sa.String(length=16), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=28, scale=8), nullable=False),
        sa.Column("apr_pct", sa.Numeric(precision=28, scale=8), nullable=False),
        sa.Column("accrued_earnings", sa.Numeric(precision=28, scale=8), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("read_only", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_earn_snapshots_user_id", "earn_snapshots", ["user_id"])
    op.create_index("ix_earn_snapshots_asset", "earn_snapshots", ["asset"])
    op.create_index("ix_earn_user_time", "earn_snapshots", ["user_id", "as_of"])

    op.create_table(
        "auto_invest_plans",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("user_id", sa.String(length=40), nullable=False),
        sa.Column("external_id", sa.String(length=64), nullable=False),
        sa.Column("source_asset", sa.String(length=16), nullable=False),
        sa.Column("target_asset", sa.String(length=16), nullable=False),
        sa.Column("amount_per_cycle", sa.Numeric(precision=28, scale=8), nullable=False),
        sa.Column("frequency", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_only", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_auto_invest_plans_user_id", "auto_invest_plans", ["user_id"])
    op.create_index("ix_autoinvest_user_created", "auto_invest_plans", ["user_id", "created_at"])

    op.create_table(
        "auto_invest_executions",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("user_id", sa.String(length=40), nullable=False),
        sa.Column("plan_external_id", sa.String(length=64), nullable=False),
        sa.Column("target_asset", sa.String(length=16), nullable=False),
        sa.Column("amount", sa.Numeric(precision=28, scale=8), nullable=False),
        sa.Column("price", sa.Numeric(precision=28, scale=8), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=28, scale=8), nullable=False),
        sa.Column("fee", sa.Numeric(precision=28, scale=8), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_only", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_auto_invest_executions_user_id", "auto_invest_executions", ["user_id"])
    op.create_index(
        "ix_auto_invest_executions_plan_external_id",
        "auto_invest_executions",
        ["plan_external_id"],
    )
    op.create_index(
        "ix_autoinvest_exec_user_time", "auto_invest_executions", ["user_id", "executed_at"]
    )


def downgrade() -> None:
    op.drop_table("auto_invest_executions")
    op.drop_table("auto_invest_plans")
    op.drop_table("earn_snapshots")
    op.drop_table("ai_providers")
    op.drop_table("oauth_authorization_requests")
    op.drop_table("user_oauth_identities")
    op.drop_table("user_invites")
    op.drop_table("user_recovery_codes")
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("oauth_linked")
        batch_op.drop_column("email_verified_at")
        batch_op.drop_column("mfa_required")
        batch_op.drop_column("totp_enrolled_at")
        batch_op.drop_column("totp_secret_ciphertext")
        batch_op.drop_column("totp_secret_ref")
