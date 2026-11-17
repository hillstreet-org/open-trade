"""agent layer: providers, knowledge, memory, skills, tools, improvement

Revision ID: b7c41e9a2d63
Revises: 85abc65d2f29
Create Date: 2026-11-18 00:00:00.000000

Adds the tables the professional agent layer needs, plus ``ai_providers``.

``ai_providers`` is created here rather than in the feature-schema migration so
that the ORM and Alembic agree: the drift test compares ``Base.metadata``
against the migrated schema, and a table that exists in only one of them is a
real defect, not a test artefact.

Paper trading only: no table here has an exchange-key, API-secret or
order-placement column, and none may gain one.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7c41e9a2d63"
down_revision: Union[str, None] = "b7c41e9a2d10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # -- AI providers ------------------------------------------------------
    # ``ai_providers`` is created by the feature-schema migration
    # (b7c41e9a2d10), which this revision revises. It is deliberately NOT
    # created here: two migrations creating one table is a real defect, and
    # the feature migration owns the richer column set (ciphertext, masked
    # hint, fingerprint, revoked_at) that the provider manager needs.

    # -- Knowledge base ----------------------------------------------------
    op.create_table(
        "agent_knowledge_documents",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("source_uri", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "slug", name="agent_knowledge_documents_user_slug_uniq"
        ),
    )
    op.create_index("ix_agent_knowledge_documents_user_id", "agent_knowledge_documents", ["user_id"])
    op.create_index("ix_agent_knowledge_documents_kind", "agent_knowledge_documents", ["kind"])
    op.create_index("ix_agent_knowledge_documents_enabled", "agent_knowledge_documents", ["enabled"])

    # -- Persistent memory -------------------------------------------------
    op.create_table(
        "agent_memory_entries",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=40), nullable=True),
        sa.Column("agent", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("importance", sa.Numeric(precision=4, scale=3), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=4, scale=3), nullable=False),
        sa.Column("support", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("use_count", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["account_id"], ["trading_accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_memory_entries_user_agent", "agent_memory_entries", ["user_id", "agent", "kind"]
    )
    op.create_index("ix_agent_memory_entries_created_at", "agent_memory_entries", ["created_at"])
    op.create_index("ix_agent_memory_entries_run_id", "agent_memory_entries", ["run_id"])

    # -- Skills registry ---------------------------------------------------
    op.create_table(
        "agent_skills",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=True),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("triggers", sa.JSON(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("allowed_tools", sa.JSON(), nullable=False),
        sa.Column("agents", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("revision", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_agent_skills_enabled", "agent_skills", ["enabled"])

    # -- Tool / plugin registry --------------------------------------------
    op.create_table(
        "agent_tool_registry",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("required_scopes", sa.JSON(), nullable=False),
        sa.Column("effect", sa.String(length=16), nullable=False),
        sa.Column("returns", sa.String(length=32), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "agent_tool_invocations",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=40), nullable=True),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("agent", sa.String(length=64), nullable=True),
        sa.Column("tool", sa.String(length=80), nullable=False),
        sa.Column("arguments", sa.JSON(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("refused", sa.Boolean(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["account_id"], ["trading_accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_tool_invocations_user_created",
        "agent_tool_invocations",
        ["user_id", "created_at"],
    )
    op.create_index("ix_agent_tool_invocations_run_id", "agent_tool_invocations", ["run_id"])
    op.create_index("ix_agent_tool_invocations_tool", "agent_tool_invocations", ["tool"])

    # -- Self-improvement findings -----------------------------------------
    op.create_table(
        "agent_improvement_findings",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("agent", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("proposal", sa.Text(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("run_ids", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reviewed_by", sa.String(length=64), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_improvement_findings_user_status",
        "agent_improvement_findings",
        ["user_id", "status", "severity"],
    )
    op.create_index("ix_agent_improvement_findings_agent", "agent_improvement_findings", ["agent"])


def downgrade() -> None:
    op.drop_index("ix_agent_improvement_findings_agent", table_name="agent_improvement_findings")
    op.drop_index(
        "ix_agent_improvement_findings_user_status", table_name="agent_improvement_findings"
    )
    op.drop_table("agent_improvement_findings")

    op.drop_index("ix_agent_tool_invocations_tool", table_name="agent_tool_invocations")
    op.drop_index("ix_agent_tool_invocations_run_id", table_name="agent_tool_invocations")
    op.drop_index("ix_agent_tool_invocations_user_created", table_name="agent_tool_invocations")
    op.drop_table("agent_tool_invocations")
    op.drop_table("agent_tool_registry")

    op.drop_index("ix_agent_skills_enabled", table_name="agent_skills")
    op.drop_table("agent_skills")

    op.drop_index("ix_agent_memory_entries_run_id", table_name="agent_memory_entries")
    op.drop_index("ix_agent_memory_entries_created_at", table_name="agent_memory_entries")
    op.drop_index("ix_agent_memory_entries_user_agent", table_name="agent_memory_entries")
    op.drop_table("agent_memory_entries")

    op.drop_index("ix_agent_knowledge_documents_enabled", table_name="agent_knowledge_documents")
    op.drop_index("ix_agent_knowledge_documents_kind", table_name="agent_knowledge_documents")
    op.drop_index("ix_agent_knowledge_documents_user_id", table_name="agent_knowledge_documents")
    op.drop_table("agent_knowledge_documents")

    # ``ai_providers`` is owned by the feature-schema migration, which this
    # revision revises; it is not dropped here.
