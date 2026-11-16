"""Open Trade agent layer.

Six specialist agents plus an orchestrator, all bound by one contract:

    **An agent may describe a deterministic object, but may never define one.**

Public surface:
    AgentOrchestrator  - runs the six agents over a shared context pack
    ContextPack        - the narrowed, read-only facts an agent may cite
    AgentResult        - narrative + citations + disagreements
    reconcile_numbers  - the engine-wins reconciliation used by every agent
    ALL_AGENTS         - the six specialist agent classes
"""

from .base import Agent, DeterministicNarrator, Narrator
from .contract import AgentResult, ContextPack, ContractViolation, Fact, reconcile_numbers
from .orchestrator import AgentOrchestrator, CycleReport
from .specialists import (
    ALL_AGENTS,
    MarketResearchAgent,
    PaperTradingAgent,
    ReportingAgent,
    RiskAnalysisAgent,
    StrategyEvaluationAgent,
    SystemHealthAgent,
)

__all__ = [
    "Agent",
    "Narrator",
    "DeterministicNarrator",
    "AgentResult",
    "ContextPack",
    "ContractViolation",
    "Fact",
    "reconcile_numbers",
    "AgentOrchestrator",
    "CycleReport",
    "ALL_AGENTS",
    "MarketResearchAgent",
    "StrategyEvaluationAgent",
    "PaperTradingAgent",
    "RiskAnalysisAgent",
    "ReportingAgent",
    "SystemHealthAgent",
]

__version__ = "0.1.0"
