"""Open Trade agent layer.

Six specialist agents plus an orchestrator, all bound by one contract:

    **An agent may describe a deterministic object, but may never define one.**

The layer has two halves.

*Narrative* (the original half) - ``AgentOrchestrator`` runs the six specialists
over a shared ``ContextPack`` and reconciles every number they claim against the
engine. The engine always wins.

*Operating* (the professional half) - the pieces an agent needs to actually do
work across runs:

    ProviderRegistry   - the configured AI providers, joined to secrets by
                         reference so no key is ever stored in a row
    KnowledgeBase      - a retrievable corpus with verifiable citations
    Memory             - working / episodic / semantic memory across runs
    SkillRegistry      - versioned procedures, loaded only when relevant
    ToolGateway        - the only path to a side effect, with a hard
                         live-trading denylist
    SelfImprovementAnalyzer - reviews past runs and records proposed changes
    AgentRuntime       - wires all of the above into one run

Paper trading only. There is no live-order path anywhere in this package, and
the tool gateway refuses to register a tool that could create one.
"""

from .base import Agent, DeterministicNarrator, Narrator
from .catalog import BUILTIN_SKILLS, builtin_skill_registry
from .contract import (
    AgentResult,
    ContextPack,
    ContractViolation,
    Fact,
    reconcile_numbers,
    strip_placeholders,
)
from .improve import (
    DETECTORS,
    SEVERITY_ORDER,
    Finding,
    ImprovementReport,
    RunEvidence,
    SelfImprovementAnalyzer,
)
from .knowledge import (
    BM25Scorer,
    Chunk,
    Document,
    EmbeddingScorer,
    KnowledgeBase,
    RetrievedChunk,
    chunk_text,
    tokenize,
)
from .memory import (
    EpisodicMemory,
    InMemoryMemoryStore,
    Memory,
    MemoryKind,
    MemoryRecord,
    MemoryStore,
    SemanticMemory,
    WorkingMemory,
)
from .orchestrator import AgentOrchestrator, CycleReport
from .providers import (
    PROVIDER_KINDS,
    AnthropicAdapter,
    EnvSecretResolver,
    MappingSecretResolver,
    NullSecretResolver,
    OpenAICompatibleAdapter,
    fetch_openrouter_free_models,
    ProviderAdapter,
    ProviderAuthError,
    ProviderError,
    ProviderRecord,
    ProviderRegistry,
    ProviderUnavailable,
    ResolvedProvider,
    SecretResolver,
    adapter_for,
    redact,
)
from .runtime import (
    PAPER_ONLY_CLAUSE,
    SYSTEM_PROMPT,
    AgentRuntime,
    LLMNarrator,
    RunOutcome,
    RuntimeConfig,
    build_prompt,
    parse_model_json,
)
from .skills import (
    FORBIDDEN_TOOL_PREFIXES,
    Skill,
    SkillMatch,
    SkillRegistry,
    SkillValidationError,
    validate_skill,
)
from .specialists import (
    ALL_AGENTS,
    MarketResearchAgent,
    PaperTradingAgent,
    ReportingAgent,
    RiskAnalysisAgent,
    StrategyEvaluationAgent,
    SystemHealthAgent,
)
from .tools import (
    LIVE_TRADING_DENYLIST,
    SCOPES,
    ToolArgumentError,
    ToolGateway,
    ToolInvocation,
    ToolNotFound,
    ToolPolicyError,
    ToolScopeError,
    ToolSpec,
    is_live_trading_tool,
)

__all__ = [
    # -- narrative core ----------------------------------------------------
    "Agent",
    "Narrator",
    "DeterministicNarrator",
    "AgentResult",
    "ContextPack",
    "ContractViolation",
    "Fact",
    "reconcile_numbers",
    "strip_placeholders",
    "AgentOrchestrator",
    "CycleReport",
    "ALL_AGENTS",
    "MarketResearchAgent",
    "StrategyEvaluationAgent",
    "PaperTradingAgent",
    "RiskAnalysisAgent",
    "ReportingAgent",
    "SystemHealthAgent",
    # -- providers ---------------------------------------------------------
    "PROVIDER_KINDS",
    "ProviderAdapter",
    "ProviderAuthError",
    "ProviderError",
    "ProviderRecord",
    "ProviderRegistry",
    "ProviderUnavailable",
    "ResolvedProvider",
    "SecretResolver",
    "EnvSecretResolver",
    "MappingSecretResolver",
    "NullSecretResolver",
    "OpenAICompatibleAdapter",
    "fetch_openrouter_free_models",
    "AnthropicAdapter",
    "adapter_for",
    "redact",
    # -- knowledge ---------------------------------------------------------
    "KnowledgeBase",
    "Document",
    "Chunk",
    "RetrievedChunk",
    "BM25Scorer",
    "EmbeddingScorer",
    "chunk_text",
    "tokenize",
    # -- memory ------------------------------------------------------------
    "Memory",
    "MemoryKind",
    "MemoryRecord",
    "MemoryStore",
    "InMemoryMemoryStore",
    "WorkingMemory",
    "EpisodicMemory",
    "SemanticMemory",
    # -- skills ------------------------------------------------------------
    "Skill",
    "SkillMatch",
    "SkillRegistry",
    "SkillValidationError",
    "validate_skill",
    "FORBIDDEN_TOOL_PREFIXES",
    "BUILTIN_SKILLS",
    "builtin_skill_registry",
    # -- tools -------------------------------------------------------------
    "ToolGateway",
    "ToolSpec",
    "ToolInvocation",
    "ToolPolicyError",
    "ToolNotFound",
    "ToolScopeError",
    "ToolArgumentError",
    "LIVE_TRADING_DENYLIST",
    "SCOPES",
    "is_live_trading_tool",
    # -- improvement -------------------------------------------------------
    "SelfImprovementAnalyzer",
    "RunEvidence",
    "Finding",
    "ImprovementReport",
    "DETECTORS",
    "SEVERITY_ORDER",
    # -- runtime -----------------------------------------------------------
    "AgentRuntime",
    "RuntimeConfig",
    "RunOutcome",
    "LLMNarrator",
    "SYSTEM_PROMPT",
    "PAPER_ONLY_CLAUSE",
    "build_prompt",
    "parse_model_json",
]

__version__ = "0.2.0"
