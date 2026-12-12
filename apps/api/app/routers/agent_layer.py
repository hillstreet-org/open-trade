"""Agent layer API: providers, knowledge, memory, skills, tools, improvement.

Every endpoint here is scoped to the calling user. There is no cross-user read
path, and no endpoint returns a credential: provider responses carry the
*reference* name and a redacted hint, never the key.

Paper trading only. Nothing in this router can place, modify or cancel an order.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from open_trade_agents import (
    ProviderAuthError,
    ProviderError,
    ProviderUnavailable,
    SelfImprovementAnalyzer,
    fetch_openrouter_free_models,
    redact,
)
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..db import get_db
from ..models_agent import (
    AgentImprovementFinding,
    AgentKnowledgeDocument,
    AgentMemoryEntry,
    AgentToolInvocation,
    AgentToolRegistry,
    AIProvider,
)
from ..security import client_ip, require_permission
from ..services import agent_layer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent-layer", tags=["agent-layer"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class ProviderOut(BaseModel):
    id: str
    provider: str
    display_name: str
    base_url: str
    #: The *name* of the secret, never its value.
    api_key_secret_ref: str | None
    #: A redacted hint so an operator can tell two keys apart without seeing one.
    api_key_hint: str | None = None
    model_list: list[str]
    enabled: bool
    is_default: bool
    last_tested_at: Any | None = None
    last_test_ok: bool | None = None
    last_test_error: str | None = None


class ProviderCreate(BaseModel):
    provider: str = Field(pattern="^(openai|openrouter|anthropic|openai_compatible|google|mistral|local|nvidia)$")
    display_name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(pattern="^https?://")
    api_key_secret_ref: str | None = Field(default=None, max_length=120)
    model_list: list[str] = Field(default_factory=list)
    enabled: bool = True
    is_default: bool = False


class ProviderTestOut(BaseModel):
    ok: bool
    provider_id: str
    models: list[str] = Field(default_factory=list)
    model_count: int = 0
    error: str | None = None
    simulated: bool = True


class KnowledgeOut(BaseModel):
    id: str
    slug: str
    title: str
    kind: str
    tags: list[str]
    version: int
    enabled: bool
    body_chars: int


class KnowledgeCreate(BaseModel):
    slug: str = Field(pattern="^[a-z0-9][a-z0-9._-]{1,119}$")
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1)
    kind: str = Field(default="note", pattern="^(note|policy|playbook|reference|faq|postmortem)$")
    tags: list[str] = Field(default_factory=list)


class SearchHit(BaseModel):
    citation: str
    title: str
    kind: str
    score: float
    text: str


class SearchOut(BaseModel):
    query: str
    hits: list[SearchHit]
    simulated: bool = True


class MemoryOut(BaseModel):
    id: str
    agent: str
    kind: str
    text: str
    importance: float
    confidence: float
    support: int
    run_id: str | None
    tags: list[str]
    created_at: Any


class SkillOut(BaseModel):
    slug: str
    name: str
    version: int
    description: str
    triggers: list[str]
    tags: list[str]
    allowed_tools: list[str]
    agents: list[str]
    enabled: bool
    priority: int


class ToolOut(BaseModel):
    name: str
    description: str
    effect: str
    required_scopes: list[str]
    enabled: bool
    tags: list[str]


class InvocationOut(BaseModel):
    id: str
    tool: str
    agent: str | None
    run_id: str | None
    ok: bool
    refused: bool
    error: str | None
    duration_ms: int
    created_at: Any


class FindingOut(BaseModel):
    id: str
    agent: str
    kind: str
    severity: str
    title: str
    detail: str
    proposal: str
    status: str
    run_ids: list[str]
    created_at: Any


class ReviewOut(BaseModel):
    runs_analyzed: int
    findings: list[FindingOut]
    written: int
    simulated: bool = True


class RuntimeOut(BaseModel):
    narrator: dict[str, Any]
    providers: list[dict[str, Any]]
    knowledge: dict[str, Any]
    skills: dict[str, Any]
    tools: dict[str, Any]
    memory: dict[str, Any]
    config: dict[str, Any]
    simulated: bool = True


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------


@router.get("/providers", response_model=list[ProviderOut])
def list_providers(
    user=Depends(require_permission("agent:read")), db: Session = Depends(get_db)
) -> list[ProviderOut]:
    rows = db.scalars(
        select(AIProvider)
        .where(AIProvider.user_id == user.id)
        .order_by(AIProvider.is_default.desc(), AIProvider.id.asc())
    ).all()
    return [_provider_out(r) for r in rows]


def _provider_out(row: AIProvider) -> ProviderOut:
    return ProviderOut(
        id=row.id,
        provider=row.provider,
        display_name=row.display_name,
        base_url=row.base_url,
        api_key_secret_ref=row.api_key_secret_ref,
        # A hint is derived from the reference name, never from the key.
        api_key_hint=redact(row.api_key_secret_ref) if row.api_key_secret_ref else None,
        model_list=list(row.model_list or []),
        enabled=row.enabled,
        is_default=row.is_default,
        last_tested_at=row.last_tested_at,
        last_test_ok=row.last_test_ok,
        last_test_error=row.last_test_error,
    )


@router.post("/providers/openrouter-free/sync", response_model=ProviderOut, status_code=200)
def sync_openrouter_free_provider(
    request: Request,
    user=Depends(require_permission("agent:write")),
    db: Session = Depends(get_db),
) -> ProviderOut:
    """Create/update an OpenRouter provider containing every current ``:free`` model.

    Secret material is not accepted. The provider references ``OPENROUTER_API_KEY``
    in the server-side secret store. Model discovery reads OpenRouter's public
    catalogue and refreshes ordered fallbacks; call again to resync.
    """
    models = fetch_openrouter_free_models()
    if not models:
        raise HTTPException(status_code=503, detail="no OpenRouter :free models are currently listed")

    row = db.scalar(
        select(AIProvider).where(
            AIProvider.user_id == user.id,
            AIProvider.provider == "openrouter",
            AIProvider.display_name == "OpenRouter Free",
        )
    )
    created = row is None
    if row is None:
        row = AIProvider(
            user_id=user.id,
            provider="openrouter",
            display_name="OpenRouter Free",
            base_url="https://openrouter.ai/api/v1",
            api_key_secret_ref="OPENROUTER_API_KEY",
            model_list=[],
            enabled=True,
            is_default=True,
        )
        db.add(row)
        db.flush()

    row.model_list = models
    row.enabled = True
    row.is_default = True
    for other in db.scalars(
        select(AIProvider).where(AIProvider.user_id == user.id, AIProvider.is_default.is_(True))
    ).all():
        if other.id != row.id:
            other.is_default = False
    record_audit(
        db,
        action="agent_layer.provider.openrouter_free.sync",
        user_id=user.id,
        actor=user.email,
        resource_type="ai_provider",
        resource_id=row.id,
        ip_address=client_ip(request),
        detail={"model_count": len(models), "created": created, "secret_ref": "OPENROUTER_API_KEY"},
    )
    db.flush()
    return _provider_out(row)


@router.post("/providers", response_model=ProviderOut, status_code=201)
def create_provider(
    payload: ProviderCreate,
    request: Request,
    user=Depends(require_permission("agent:write")),
    db: Session = Depends(get_db),
) -> ProviderOut:
    """Register a provider.

    The request carries a *secret reference*, not a key. If a caller sends
    something that looks like a raw key, it is refused rather than stored: a
    key in a request body is a key in a log.
    """
    if payload.api_key_secret_ref and _looks_like_raw_key(payload.api_key_secret_ref):
        raise HTTPException(
            status_code=422,
            detail=(
                "api_key_secret_ref must be the NAME of a server-side secret, "
                "not the key itself. Store the key in the secret store and pass its name."
            ),
        )

    if payload.is_default:
        for other in db.scalars(
            select(AIProvider).where(AIProvider.user_id == user.id, AIProvider.is_default.is_(True))
        ).all():
            other.is_default = False

    row = AIProvider(
        user_id=user.id,
        provider=payload.provider,
        display_name=payload.display_name,
        base_url=payload.base_url.rstrip("/"),
        api_key_secret_ref=payload.api_key_secret_ref,
        model_list=payload.model_list,
        enabled=payload.enabled,
        is_default=payload.is_default,
    )
    db.add(row)
    record_audit(
        db,
        action="agent_layer.provider.create",
        user_id=user.id,
        actor=user.email,
        resource_type="ai_provider",
        resource_id=row.id,
        ip_address=client_ip(request),
        detail={"provider": payload.provider, "secret_ref": payload.api_key_secret_ref},
    )
    db.flush()
    return _provider_out(row)


def _looks_like_raw_key(value: str) -> bool:
    """Heuristic: a secret *name* is short and has no key-shaped prefix."""
    lowered = value.lower()
    if lowered.startswith(("sk-", "sk_", "sk-or-", "ghp_", "xoxb-", "aiza")):
        return True
    # A real key is long and has no separators a name would use.
    return len(value) > 60 and " " not in value


@router.post("/providers/{provider_id}/test", response_model=ProviderTestOut)
def test_provider(
    provider_id: str,
    user=Depends(require_permission("agent:write")),
    db: Session = Depends(get_db),
) -> ProviderTestOut:
    """Verify a provider with a real models-list call.

    This is the only place a credential is materialised, and it is used for one
    outbound request. The result records success or the error *message*, never
    the key.
    """
    row = db.scalar(
        select(AIProvider).where(AIProvider.id == provider_id, AIProvider.user_id == user.id)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="provider not found")

    registry = agent_layer.load_provider_registry(db, user_id=user.id)
    try:
        adapter = registry.adapter(provider_id)
        models = adapter.list_models()
    except ProviderAuthError as exc:
        row.last_test_ok = False
        row.last_test_error = str(exc)[:2000]
        db.flush()
        return ProviderTestOut(ok=False, provider_id=provider_id, error=str(exc))
    except (ProviderUnavailable, ProviderError) as exc:
        row.last_test_ok = False
        row.last_test_error = str(exc)[:2000]
        db.flush()
        return ProviderTestOut(ok=False, provider_id=provider_id, error=str(exc))
    except Exception as exc:  # noqa: BLE001 - a vendor error must not 500 the API
        row.last_test_ok = False
        row.last_test_error = f"{type(exc).__name__}: {exc}"[:2000]
        db.flush()
        return ProviderTestOut(ok=False, provider_id=provider_id, error=row.last_test_error)

    from datetime import datetime, timezone

    row.last_tested_at = datetime.now(timezone.utc)
    row.last_test_ok = True
    row.last_test_error = None
    if models:
        row.model_list = models[:200]
    db.flush()
    return ProviderTestOut(
        ok=True, provider_id=provider_id, models=models[:50], model_count=len(models)
    )


# ---------------------------------------------------------------------------
# Knowledge
# ---------------------------------------------------------------------------


@router.get("/knowledge", response_model=list[KnowledgeOut])
def list_knowledge(
    limit: int = Query(default=50, ge=1, le=200),
    user=Depends(require_permission("agent:read")),
    db: Session = Depends(get_db),
) -> list[KnowledgeOut]:
    rows = db.scalars(
        select(AgentKnowledgeDocument)
        .where(
            (AgentKnowledgeDocument.user_id == user.id)
            | (AgentKnowledgeDocument.user_id.is_(None))
        )
        .order_by(AgentKnowledgeDocument.slug.asc())
        .limit(limit)
    ).all()
    return [
        KnowledgeOut(
            id=r.id,
            slug=r.slug,
            title=r.title,
            kind=r.kind,
            tags=list(r.tags or []),
            version=r.version,
            enabled=r.enabled,
            body_chars=len(r.body or ""),
        )
        for r in rows
    ]


@router.post("/knowledge", response_model=KnowledgeOut, status_code=201)
def create_knowledge(
    payload: KnowledgeCreate,
    request: Request,
    user=Depends(require_permission("agent:write")),
    db: Session = Depends(get_db),
) -> KnowledgeOut:
    existing = db.scalar(
        select(AgentKnowledgeDocument).where(
            AgentKnowledgeDocument.user_id == user.id,
            AgentKnowledgeDocument.slug == payload.slug,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"document {payload.slug!r} already exists")

    row = AgentKnowledgeDocument(
        user_id=user.id,
        slug=payload.slug,
        title=payload.title,
        kind=payload.kind,
        body=payload.body,
        tags=payload.tags,
    )
    db.add(row)
    record_audit(
        db,
        action="agent_layer.knowledge.create",
        user_id=user.id,
        actor=user.email,
        resource_type="agent_knowledge_document",
        resource_id=row.id,
        ip_address=client_ip(request),
        detail={"slug": payload.slug},
    )
    db.flush()
    return KnowledgeOut(
        id=row.id,
        slug=row.slug,
        title=row.title,
        kind=row.kind,
        tags=list(row.tags or []),
        version=row.version,
        enabled=row.enabled,
        body_chars=len(row.body),
    )


@router.get("/knowledge/search", response_model=SearchOut)
def search_knowledge(
    q: str = Query(min_length=1, max_length=500),
    limit: int = Query(default=5, ge=1, le=20),
    user=Depends(require_permission("agent:read")),
    db: Session = Depends(get_db),
) -> SearchOut:
    """Retrieve passages with citations. Deterministic: same query, same order."""
    kb = agent_layer.load_knowledge(db, user_id=user.id)
    hits = kb.search(q, limit=limit)
    return SearchOut(
        query=q,
        hits=[
            SearchHit(
                citation=h.citation,
                title=h.title,
                kind=h.kind,
                score=round(h.score, 4),
                text=h.chunk.text,
            )
            for h in hits
        ],
    )


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------


@router.get("/memory", response_model=list[MemoryOut])
def list_memory(
    kind: str | None = Query(default=None, pattern="^(working|episodic|semantic)$"),
    agent: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    user=Depends(require_permission("agent:read")),
    db: Session = Depends(get_db),
) -> list[MemoryOut]:
    stmt = select(AgentMemoryEntry).where(AgentMemoryEntry.user_id == user.id)
    if kind:
        stmt = stmt.where(AgentMemoryEntry.kind == kind)
    if agent:
        stmt = stmt.where(AgentMemoryEntry.agent == agent)
    rows = db.scalars(stmt.order_by(AgentMemoryEntry.created_at.desc()).limit(limit)).all()
    return [
        MemoryOut(
            id=r.id,
            agent=r.agent,
            kind=r.kind,
            text=r.text,
            importance=float(r.importance),
            confidence=float(r.confidence),
            support=int(r.support),
            run_id=r.run_id,
            tags=list(r.tags or []),
            created_at=r.created_at,
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------


@router.get("/skills", response_model=list[SkillOut])
def list_skills(
    user=Depends(require_permission("agent:read")), db: Session = Depends(get_db)
) -> list[SkillOut]:
    registry = agent_layer.load_skills(db, user_id=user.id)
    return [
        SkillOut(
            slug=s.slug,
            name=s.name,
            version=s.version,
            description=s.description,
            triggers=list(s.triggers),
            tags=list(s.tags),
            allowed_tools=list(s.allowed_tools),
            agents=list(s.agents),
            enabled=s.enabled,
            priority=s.priority,
        )
        for s in registry.all()
    ]


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@router.get("/tools", response_model=list[ToolOut])
def list_tools(
    user=Depends(require_permission("agent:read")), db: Session = Depends(get_db)
) -> list[ToolOut]:
    rows = db.scalars(
        select(AgentToolRegistry)
        .where(
            (AgentToolRegistry.user_id == user.id) | (AgentToolRegistry.user_id.is_(None))
        )
        .order_by(AgentToolRegistry.name.asc())
    ).all()
    return [
        ToolOut(
            name=r.name,
            description=r.description,
            effect=r.effect,
            required_scopes=list(r.required_scopes or []),
            enabled=r.enabled,
            tags=list(r.tags or []),
        )
        for r in rows
    ]


@router.get("/invocations", response_model=list[InvocationOut])
def list_invocations(
    limit: int = Query(default=50, ge=1, le=200),
    user=Depends(require_permission("agent:read")),
    db: Session = Depends(get_db),
) -> list[InvocationOut]:
    rows = db.scalars(
        select(AgentToolInvocation)
        .where(AgentToolInvocation.user_id == user.id)
        .order_by(AgentToolInvocation.created_at.desc())
        .limit(limit)
    ).all()
    return [
        InvocationOut(
            id=r.id,
            tool=r.tool,
            agent=r.agent,
            run_id=r.run_id,
            ok=r.ok,
            refused=r.refused,
            error=r.error,
            duration_ms=r.duration_ms,
            created_at=r.created_at,
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Self-improvement
# ---------------------------------------------------------------------------


@router.get("/improvements", response_model=list[FindingOut])
def list_improvements(
    status: str | None = Query(default=None, pattern="^(proposed|accepted|rejected|applied)$"),
    limit: int = Query(default=50, ge=1, le=200),
    user=Depends(require_permission("agent:read")),
    db: Session = Depends(get_db),
) -> list[FindingOut]:
    stmt = select(AgentImprovementFinding).where(AgentImprovementFinding.user_id == user.id)
    if status:
        stmt = stmt.where(AgentImprovementFinding.status == status)
    rows = db.scalars(
        stmt.order_by(AgentImprovementFinding.created_at.desc()).limit(limit)
    ).all()
    return [_finding_out(r) for r in rows]


def _finding_out(row: AgentImprovementFinding) -> FindingOut:
    return FindingOut(
        id=row.id,
        agent=row.agent,
        kind=row.kind,
        severity=row.severity,
        title=row.title,
        detail=row.detail,
        proposal=row.proposal,
        status=row.status,
        run_ids=list(row.run_ids or []),
        created_at=row.created_at,
    )


@router.post("/improvements/review", response_model=ReviewOut)
def review_runs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    user=Depends(require_permission("agent:write")),
    db: Session = Depends(get_db),
) -> ReviewOut:
    """Run the analyzer over recent runs and record what it proposes.

    The analyzer only ever writes ``status='proposed'``. Accepting or applying a
    finding is a human action, deliberately not exposed here.
    """
    evidence = agent_layer.load_run_evidence(db, user_id=user.id, limit=limit)
    analyzer = SelfImprovementAnalyzer()
    report = analyzer.analyze(evidence)
    written = agent_layer.persist_findings(db, user_id=user.id, report=report)
    record_audit(
        db,
        action="agent_layer.improvements.review",
        user_id=user.id,
        actor=user.email,
        resource_type="agent_improvement_finding",
        resource_id=None,
        ip_address=client_ip(request),
        detail={"runs": len(evidence), "findings": len(report.findings), "written": len(written)},
    )
    db.flush()
    return ReviewOut(
        runs_analyzed=len(evidence),
        findings=[_finding_out(r) for r in written],
        written=len(written),
    )


# ---------------------------------------------------------------------------
# Introspection
# ---------------------------------------------------------------------------


@router.get("/runtime", response_model=RuntimeOut)
def describe_runtime(
    user=Depends(require_permission("agent:read")), db: Session = Depends(get_db)
) -> RuntimeOut:
    """A secret-free description of how this user's runtime is wired."""
    runtime = agent_layer.build_runtime(db, user_id=user.id)
    described = runtime.describe()
    return RuntimeOut(**described)
