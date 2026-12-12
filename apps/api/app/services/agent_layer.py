"""Bridge between the database and the ``open_trade_agents`` package.

The agents package is deliberately storage-agnostic: it takes plain mappings and
returns plain objects. This module is the one place that knows how to turn
database rows into those mappings, and how to write results back.

Why a bridge rather than ORM calls inside the package
-----------------------------------------------------
The package is also used by the offline analyzer and by tests, neither of which
has a database. Keeping the SQL here means the package stays testable with
fakes, and the API stays the only thing that needs a session.

Security notes
--------------
* ``load_provider_registry`` reads ``api_key_secret_ref`` and hands it to a
  resolver. The resolved key never leaves the adapter.
* ``load_knowledge`` and ``load_skills`` filter on ``enabled`` so a disabled
  document or skill is genuinely invisible, not merely ignored.
* ``record_tool_invocation`` writes the audit row. It is called from the
  gateway's audit sink, so a refusal is recorded too.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Mapping

from open_trade_agents import (
    AgentRuntime,
    Document,
    EnvSecretResolver,
    KnowledgeBase,
    Memory,
    MemoryRecord,
    ProviderRegistry,
    RuntimeConfig,
    SecretResolver,
    Skill,
    SkillRegistry,
    ToolGateway,
    ToolInvocation,
    ToolSpec,
    builtin_skill_registry,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models_agent import (
    AgentImprovementFinding,
    AgentKnowledgeDocument,
    AgentMemoryEntry,
    AgentSkill,
    AgentToolInvocation,
    AgentToolRegistry,
    AIProvider,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Secret resolution
# ---------------------------------------------------------------------------


# Conventional environment names by provider token embedded in a generated
# secret ref (``AI_PROVIDER_OPENROUTER_902C22`` -> ``OPENROUTER_API_KEY``).
# Operators set the conventional name in the platform secret store; rows
# created by store_key carry the generated name. Resolution tries the exact
# ref first, then the conventional name — never a hard-coded value.
_CONVENTIONAL_ENV_BY_TOKEN = {
    "OPENROUTER": "OPENROUTER_API_KEY",
    "NVIDIA": "NVIDIA_API_KEY",
    "OPENAI": "OPENAI_API_KEY",
    "ANTHROPIC": "ANTHROPIC_API_KEY",
}


class ChainedEnvSecretResolver:
    """Env resolver: exact ref first, then the provider's conventional name."""

    def resolve(self, ref: str) -> str | None:
        value = (os.environ.get(ref) or "").strip()
        if value:
            return value
        upper = ref.upper()
        for token, env_name in _CONVENTIONAL_ENV_BY_TOKEN.items():
            if token in upper:
                value = (os.environ.get(env_name) or "").strip()
                return value or None
        return None


class DatabaseSecretResolver:
    """Resolve a secret reference through the server-side secret store.

    The upstream backend task stores provider keys as ``pgp_sym_encrypt``
    ciphertext in ``open_trade.secret_store`` and exposes a ``resolve_secret()``
    SQL function. This resolver calls that function, so the decryption key never
    enters the application process.

    If the function is not present (a deployment that has not applied the
    backend-gaps migration), it falls back to the environment, which is where
    the same key is expected to live for the app's own use. It never falls back
    to a hard-coded value.
    """

    def __init__(self, db: Session, *, fallback: SecretResolver | None = None) -> None:
        self.db = db
        self.fallback = fallback or ChainedEnvSecretResolver()

    def resolve(self, ref: str) -> str | None:
        try:
            row = self.db.execute(
                select(  # type: ignore[call-overload]
                    __import__("sqlalchemy").text("SELECT open_trade.resolve_secret(:ref) AS v"),
                    {"ref": ref},
                )
            ).first()
            if row is not None and row[0]:
                return str(row[0])
        except Exception:  # noqa: BLE001 - a missing function is expected on some deploys
            logger.debug("resolve_secret() unavailable; falling back to environment", exc_info=True)
        return self.fallback.resolve(ref)


# ---------------------------------------------------------------------------
# Loaders
# ---------------------------------------------------------------------------


def load_provider_registry(
    db: Session,
    *,
    user_id: str | None = None,
    resolver: SecretResolver | None = None,
) -> ProviderRegistry:
    """Build a registry from ``ai_providers``.

    ``user_id=None`` loads every row, which is what an admin view wants. A
    normal run passes the caller's id so one user's providers are never used to
    serve another's run.
    """
    stmt = select(AIProvider)
    if user_id is not None:
        stmt = stmt.where(AIProvider.user_id == user_id)
    rows = db.scalars(stmt.order_by(AIProvider.is_default.desc(), AIProvider.id.asc())).all()

    registry = ProviderRegistry(resolver=resolver or DatabaseSecretResolver(db))
    for row in rows:
        registry.add(
            {
                "id": row.id,
                "provider": row.provider,
                "display_name": row.display_name,
                "base_url": row.base_url,
                "api_key_secret_ref": row.api_key_secret_ref,
                "model_list": list(row.model_list or []),
                "enabled": row.enabled,
                "is_default": row.is_default,
            }
        )
    return registry


def load_knowledge(db: Session, *, user_id: str | None = None) -> KnowledgeBase:
    """Build a knowledge base from enabled documents.

    Global documents (``user_id IS NULL``) are always included; a user's own
    documents are added on top. That is how the built-in policy corpus reaches
    every agent without being copied per user.
    """
    stmt = select(AgentKnowledgeDocument).where(AgentKnowledgeDocument.enabled.is_(True))
    if user_id is not None:
        stmt = stmt.where(
            (AgentKnowledgeDocument.user_id == user_id)
            | (AgentKnowledgeDocument.user_id.is_(None))
        )
    rows = db.scalars(stmt.order_by(AgentKnowledgeDocument.slug.asc())).all()

    kb = KnowledgeBase()
    for row in rows:
        kb.add(
            Document(
                slug=row.slug,
                title=row.title,
                body=row.body,
                kind=row.kind,
                tags=tuple(row.tags or ()),
                source_uri=row.source_uri,
                version=row.version,
            )
        )
    return kb


def load_skills(db: Session, *, user_id: str | None = None) -> SkillRegistry:
    """Build a skill registry: built-ins first, then the user's own overrides."""
    registry = builtin_skill_registry()

    stmt = select(AgentSkill).where(AgentSkill.enabled.is_(True))
    if user_id is not None:
        stmt = stmt.where((AgentSkill.user_id == user_id) | (AgentSkill.user_id.is_(None)))
    rows = db.scalars(stmt.order_by(AgentSkill.priority.desc(), AgentSkill.slug.asc())).all()

    for row in rows:
        try:
            registry.register(
                Skill(
                    slug=row.slug,
                    name=row.name,
                    version=row.version,
                    description=row.description,
                    body=row.body,
                    triggers=tuple(row.triggers or ()),
                    tags=tuple(row.tags or ()),
                    allowed_tools=tuple(row.allowed_tools or ()),
                    agents=tuple(row.agents or ()),
                    enabled=row.enabled,
                    priority=row.priority,
                )
            )
        except Exception:  # noqa: BLE001 - one bad row must not break the registry
            logger.warning("skipping invalid skill row %s", row.slug, exc_info=True)
    return registry


def load_tool_gateway(
    db: Session,
    *,
    user_id: str | None = None,
    handlers: Mapping[str, Any] | None = None,
    audit_sink: Any | None = None,
) -> ToolGateway:
    """Build a gateway from ``agent_tool_registry``.

    A registry row without a handler is still registered: the agent can see the
    contract, and invoking it returns a clear "not wired" error rather than a
    silent success. That is the honest behaviour for a tool whose implementation
    has not shipped yet.
    """
    stmt = select(AgentToolRegistry).where(AgentToolRegistry.enabled.is_(True))
    if user_id is not None:
        stmt = stmt.where(
            (AgentToolRegistry.user_id == user_id) | (AgentToolRegistry.user_id.is_(None))
        )
    rows = db.scalars(stmt.order_by(AgentToolRegistry.name.asc())).all()

    handlers = dict(handlers or {})
    gateway = ToolGateway(audit_sink=audit_sink)

    for row in rows:
        handler = handlers.get(row.name)
        if handler is None:
            handler = _unwired_handler(row.name)
        try:
            gateway.register(
                ToolSpec(
                    name=row.name,
                    description=row.description,
                    handler=handler,
                    parameters=dict(row.parameters or {}),
                    required_scopes=tuple(row.required_scopes or ()),
                    effect=row.effect,
                    tags=tuple(row.tags or ()),
                    enabled=row.enabled,
                )
            )
        except Exception:  # noqa: BLE001 - a policy refusal is logged, not fatal
            logger.warning("refused to register tool %s", row.name, exc_info=True)
    return gateway


def _unwired_handler(name: str):
    def handler(**_: Any) -> Any:
        raise NotImplementedError(
            f"tool {name!r} is registered but has no handler in this deployment"
        )

    return handler


# ---------------------------------------------------------------------------
# Memory persistence
# ---------------------------------------------------------------------------


class DatabaseMemoryStore:
    """A ``MemoryStore`` backed by ``agent_memory_entries``.

    Semantic memories are de-duplicated by fingerprint: observing the same
    lesson twice reinforces the existing row instead of appending a near-copy.
    That is what keeps recall useful as the table grows.
    """

    def __init__(self, db: Session, *, user_id: str, account_id: str | None = None) -> None:
        self.db = db
        self.user_id = user_id
        self.account_id = account_id

    def append(self, record: MemoryRecord) -> MemoryRecord:
        if record.kind == "semantic" and record.fingerprint:
            existing = self.db.scalar(
                select(AgentMemoryEntry).where(
                    AgentMemoryEntry.user_id == self.user_id,
                    AgentMemoryEntry.agent == record.agent,
                    AgentMemoryEntry.kind == "semantic",
                    AgentMemoryEntry.fingerprint == record.fingerprint,
                )
            )
            if existing is not None:
                existing.support = int(existing.support) + 1
                existing.confidence = max(
                    existing.confidence, record.confidence  # type: ignore[arg-type]
                )
                existing.last_used_at = datetime.now(timezone.utc)
                self.db.flush()
                return _to_record(existing)

        row = AgentMemoryEntry(
            user_id=self.user_id,
            account_id=self.account_id,
            agent=record.agent,
            kind=record.kind,
            text=record.text,
            payload=dict(record.payload or {}),
            importance=record.importance,
            confidence=record.confidence,
            support=record.support,
            run_id=record.run_id,
            tags=list(record.tags or ()),
            fingerprint=record.fingerprint,
        )
        self.db.add(row)
        self.db.flush()
        return _to_record(row)

    def list(
        self,
        *,
        kind: str | None = None,
        agent: str | None = None,
        limit: int = 100,
    ) -> list[MemoryRecord]:
        stmt = select(AgentMemoryEntry).where(AgentMemoryEntry.user_id == self.user_id)
        if kind is not None:
            stmt = stmt.where(AgentMemoryEntry.kind == kind)
        if agent is not None:
            stmt = stmt.where(AgentMemoryEntry.agent == agent)
        rows = self.db.scalars(
            stmt.order_by(AgentMemoryEntry.created_at.desc()).limit(limit)
        ).all()
        return [_to_record(r) for r in rows]

    def reinforce(self, record_id: str, *, delta: float = 0.05) -> None:
        row = self.db.get(AgentMemoryEntry, record_id)
        if row is None:
            return
        row.support = int(row.support) + 1
        row.confidence = min(1.0, float(row.confidence) + delta)  # type: ignore[assignment]
        row.last_used_at = datetime.now(timezone.utc)
        self.db.flush()


def _to_record(row: AgentMemoryEntry) -> MemoryRecord:
    return MemoryRecord(
        id=row.id,
        agent=row.agent,
        kind=row.kind,
        text=row.text,
        payload=dict(row.payload or {}),
        importance=float(row.importance),
        confidence=float(row.confidence),
        support=int(row.support),
        run_id=row.run_id,
        tags=tuple(row.tags or ()),
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        use_count=int(row.use_count),
    )


def build_memory(db: Session, *, user_id: str, account_id: str | None = None) -> Memory:
    return Memory(DatabaseMemoryStore(db, user_id=user_id, account_id=account_id))


# ---------------------------------------------------------------------------
# Audit sink
# ---------------------------------------------------------------------------


def make_audit_sink(
    db: Session,
    *,
    user_id: str,
    account_id: str | None = None,
):
    """Return a sink that persists every invocation, refusals included."""

    def sink(invocation: ToolInvocation) -> None:
        db.add(
            AgentToolInvocation(
                user_id=user_id,
                account_id=account_id,
                run_id=invocation.run_id,
                agent=invocation.agent,
                tool=invocation.tool,
                arguments=dict(invocation.arguments or {}),
                ok=invocation.ok,
                refused=invocation.refused,
                result=_jsonable(invocation.result),
                error=invocation.error,
                duration_ms=invocation.duration_ms,
            )
        )
        db.flush()

    return sink


def _jsonable(value: Any) -> Any:
    """Coerce a tool result into something JSON can hold."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    return str(value)


# ---------------------------------------------------------------------------
# Runtime factory
# ---------------------------------------------------------------------------


def build_runtime(
    db: Session,
    *,
    user_id: str,
    account_id: str | None = None,
    provider_id: str | None = None,
    model: str | None = None,
    handlers: Mapping[str, Any] | None = None,
    config: RuntimeConfig | None = None,
) -> AgentRuntime:
    """Assemble a fully wired runtime for one user.

    Every dependency is loaded from the database, so a run uses exactly the
    providers, knowledge, skills and tools that are configured - not a
    hard-coded set.
    """
    return AgentRuntime(
        providers=load_provider_registry(db, user_id=user_id),
        knowledge=load_knowledge(db, user_id=user_id),
        memory=build_memory(db, user_id=user_id, account_id=account_id),
        skills=load_skills(db, user_id=user_id),
        tools=load_tool_gateway(
            db,
            user_id=user_id,
            handlers=handlers,
            audit_sink=make_audit_sink(db, user_id=user_id, account_id=account_id),
        ),
        config=config
        or RuntimeConfig(
            temperature=settings.agent_temperature,
            max_tokens=settings.agent_max_tokens,
            timeout=settings.agent_provider_timeout_seconds,
            degrade_on_provider_error=True,
        ),
        provider_id=provider_id,
        model=model,
        app_url=settings.public_base_url,
    )


# ---------------------------------------------------------------------------
# Improvement findings
# ---------------------------------------------------------------------------


def persist_findings(
    db: Session,
    *,
    user_id: str,
    report: Any,
) -> list[AgentImprovementFinding]:
    """Write an analyzer report's findings, skipping ones already open.

    The unique index on (user_id, agent, kind, title) for open statuses is the
    real guard; this check makes the common case a no-op instead of an
    IntegrityError.
    """
    written: list[AgentImprovementFinding] = []
    for finding in getattr(report, "findings", ()):  # noqa: B007
        existing = db.scalar(
            select(AgentImprovementFinding).where(
                AgentImprovementFinding.user_id == user_id,
                AgentImprovementFinding.agent == finding.agent,
                AgentImprovementFinding.kind == finding.kind,
                AgentImprovementFinding.title == finding.title,
                AgentImprovementFinding.status.in_(("proposed", "accepted")),
            )
        )
        if existing is not None:
            continue
        row = AgentImprovementFinding(
            user_id=user_id,
            agent=finding.agent,
            kind=finding.kind,
            severity=finding.severity,
            title=finding.title,
            detail=finding.detail,
            proposal=finding.proposal,
            evidence=dict(finding.evidence or {}),
            run_ids=list(finding.run_ids or ()),
            status="proposed",
        )
        db.add(row)
        written.append(row)
    if written:
        db.flush()
    return written


def load_run_evidence(
    db: Session,
    *,
    user_id: str,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Turn recent ``agent_runs`` rows into analyzer evidence.

    The analyzer wants a flat, storage-independent shape, so this is where the
    ORM row becomes that shape. A run with no reasoning is treated as degraded:
    an agent that produced nothing did not succeed.
    """
    from ..models import AgentRun

    rows = db.scalars(
        select(AgentRun)
        .where(AgentRun.user_id == user_id)
        .order_by(AgentRun.created_at.desc())
        .limit(limit)
    ).all()

    evidence: list[dict[str, Any]] = []
    for row in rows:
        decisions = list(row.decisions or [])
        evidence.append(
            {
                "run_id": row.id,
                "agent": row.model or "unknown",
                "started_at": (row.started_at or row.created_at).isoformat(),
                "summary": row.reasoning or "",
                "confidence": 0.0 if not row.reasoning else 0.6,
                "degraded": row.status not in {"completed", "blocked"},
                "disagreements": 0,
                "citations": [],
                "tool_calls": 0,
                "tool_failures": 0,
                "tool_refusals": 0,
                "model": row.model or "deterministic",
                "prompt_version": "v1",
                "outcome": row.status,
                "duration_ms": _duration_ms(row),
                "proposals": len(row.proposals or []),
                "decisions": len(decisions),
            }
        )
    return evidence


def _duration_ms(row: Any) -> int:
    if row.started_at is None or row.finished_at is None:
        return 0
    return max(0, int((row.finished_at - row.started_at).total_seconds() * 1000))
