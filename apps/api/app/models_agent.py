"""SQLAlchemy models for the professional AI agent layer.

These mirror ``database/migrations/20261118_agent_layer.sql`` exactly. They are
kept in a separate module from ``models.py`` so the agent layer can be imported
(and tested) without pulling in the whole trading schema, and so the diff to the
existing models file stays reviewable.

Design notes
------------
* **No credential column exists here.** ``AIProvider.api_key_secret_ref`` is a
  *reference* into the secret store, never a key. There is no exchange-key
  column anywhere in this module, by design.
* **Paper trading only.** ``AgentToolRegistry`` carries a CHECK constraint in
  the database that refuses a tool whose name looks like order placement or
  fund movement. The model does not re-implement that check - the database is
  the authority - but ``ToolSpec`` in the agents package refuses it earlier.
* **Append-only audit.** ``AgentToolInvocation`` has no update/delete policy in
  the migration, so the ORM must not offer a mutation path either.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .models import TimestampMixin, new_id, utcnow


# ---------------------------------------------------------------------------
# AI providers
# ---------------------------------------------------------------------------
# ``ai_providers`` is defined once, in ``models.py``, and created by the
# feature-schema migration (b7c41e9a2d10). It is re-exported here so the
# agent-layer modules can import it from a single place without a second
# ORM mapping of the same table (two mappings of one table is a real defect:
# SQLAlchemy raises on the duplicate class registry entry).

from .models import AIProvider  # noqa: E402,F401  (re-export)


# ---------------------------------------------------------------------------
# Knowledge base
# ---------------------------------------------------------------------------


class AgentKnowledgeDocument(Base, TimestampMixin):
    """One retrievable document. Chunking happens in the agents package."""

    __tablename__ = "agent_knowledge_documents"
    __table_args__ = (
        UniqueConstraint("user_id", "slug", name="agent_knowledge_documents_user_slug_uniq"),
        Index("ix_agent_knowledge_documents_user_id", "user_id"),
        Index("ix_agent_knowledge_documents_kind", "kind"),
        Index("ix_agent_knowledge_documents_enabled", "enabled"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("kb"))
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="note")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    source_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


# ---------------------------------------------------------------------------
# Persistent memory
# ---------------------------------------------------------------------------


class AgentMemoryEntry(Base):
    """One memory record. ``kind`` selects the tier."""

    __tablename__ = "agent_memory_entries"
    __table_args__ = (
        Index("ix_agent_memory_entries_user_agent", "user_id", "agent", "kind"),
        Index("ix_agent_memory_entries_created_at", "created_at"),
        Index("ix_agent_memory_entries_run_id", "run_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("mem"))
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("trading_accounts.id", ondelete="CASCADE"), nullable=True
    )
    agent: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    importance: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False, default=Decimal("0.500"))
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False, default=Decimal("0.500"))
    support: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


# ---------------------------------------------------------------------------
# Skills registry
# ---------------------------------------------------------------------------


class AgentSkill(Base, TimestampMixin):
    """A versioned procedure. ``user_id IS NULL`` means a built-in."""

    __tablename__ = "agent_skills"
    __table_args__ = (
        Index("ix_agent_skills_enabled", "enabled"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("skl"))
    user_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    triggers: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    allowed_tools: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    agents: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revision: Mapped[str | None] = mapped_column(String(32), nullable=True)


# ---------------------------------------------------------------------------
# Tool / plugin registry
# ---------------------------------------------------------------------------


class AgentToolRegistry(Base, TimestampMixin):
    """A tool contract. The handler lives in code; this row is the contract."""

    __tablename__ = "agent_tool_registry"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("tol"))
    user_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    required_scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    effect: Mapped[str] = mapped_column(String(16), nullable=False, default="read")
    returns: Mapped[str] = mapped_column(String(32), nullable=False, default="object")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class AgentToolInvocation(Base):
    """Append-only audit of every tool call, including refusals."""

    __tablename__ = "agent_tool_invocations"
    __table_args__ = (
        Index("ix_agent_tool_invocations_user_created", "user_id", "created_at"),
        Index("ix_agent_tool_invocations_run_id", "run_id"),
        Index("ix_agent_tool_invocations_tool", "tool"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("inv"))
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("trading_accounts.id", ondelete="CASCADE"), nullable=True
    )
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tool: Mapped[str] = mapped_column(String(80), nullable=False)
    arguments: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    refused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    result: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Self-improvement findings
# ---------------------------------------------------------------------------


class AgentImprovementFinding(Base, TimestampMixin):
    """A proposed change, produced by the analyzer and resolved by a human."""

    __tablename__ = "agent_improvement_findings"
    __table_args__ = (
        Index("ix_agent_improvement_findings_user_status", "user_id", "status", "severity"),
        Index("ix_agent_improvement_findings_agent", "agent"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("imp"))
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    agent: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    proposal: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    run_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
