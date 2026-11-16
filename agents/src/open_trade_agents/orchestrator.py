"""Agent orchestrator.

Runs the six specialist agents over one shared, deterministic context pack and
returns their narratives. The orchestrator:

* builds the pack from values the caller computed (engine, market data, risk);
* never lets an agent write to the database, place an order or read a secret;
* records every disagreement between a model and the engine;
* degrades to deterministic templates rather than failing a whole cycle.

The API layer's ``app.services.agent.AgentOrchestrator`` owns the *decision*
cycle (proposals, guards, execution). This orchestrator owns the *narrative*
cycle. Keeping them separate is what stops a model from ever reaching an order.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Iterable, Mapping

from .base import Agent, Narrator
from .contract import AgentResult, ContextPack
from .specialists import (
    ALL_AGENTS,
    MarketResearchAgent,
    PaperTradingAgent,
    ReportingAgent,
    RiskAnalysisAgent,
    StrategyEvaluationAgent,
    SystemHealthAgent,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class CycleReport:
    """The output of one narrative cycle."""

    results: list[AgentResult] = field(default_factory=list)
    degraded: bool = False
    disagreements: list[dict[str, Any]] = field(default_factory=list)

    def by_agent(self, name: str) -> AgentResult | None:
        for r in self.results:
            if r.agent == name:
                return r
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "results": [r.to_dict() for r in self.results],
            "degraded": self.degraded,
            "disagreements": list(self.disagreements),
        }


class AgentOrchestrator:
    """Coordinates the six specialist agents."""

    def __init__(
        self,
        *,
        narrator: Narrator | None = None,
        agents: Iterable[type[Agent]] | None = None,
    ) -> None:
        self.narrator = narrator
        self.agent_types = tuple(agents or ALL_AGENTS)

    def build_agents(self) -> list[Agent]:
        return [cls(narrator=self.narrator) for cls in self.agent_types]

    def run(
        self,
        *,
        market: Mapping[str, Any] | None = None,
        strategy: Mapping[str, Any] | None = None,
        trade: Mapping[str, Any] | None = None,
        risk: Mapping[str, Any] | None = None,
        portfolio: Mapping[str, Any] | None = None,
        health: Mapping[str, Any] | None = None,
    ) -> CycleReport:
        """Run every agent whose inputs were supplied.

        An agent whose inputs are absent is skipped rather than fed a fabricated
        pack - a missing input is a fact, and inventing one would violate the
        contract.
        """
        inputs: dict[str, Mapping[str, Any] | None] = {
            "market": market,
            "strategy": strategy,
            "trade": trade,
            "risk": risk,
            "portfolio": portfolio,
            "health": health,
        }

        report = CycleReport()
        for agent in self.build_agents():
            payload = inputs.get(agent.input_key)
            if payload is None:
                continue
            pack = ContextPack(agent=agent.name)
            for key, value in payload.items():
                pack.add(key, value)
            try:
                result = agent.run(pack)
            except Exception as exc:  # noqa: BLE001 - one agent must not kill the cycle
                logger.exception("agent %s failed", agent.name)
                result = AgentResult(
                    agent=agent.name,
                    summary=f"{agent.name} failed: {type(exc).__name__}: {exc}",
                    degraded=True,
                    confidence=Decimal("0"),
                )
            report.results.append(result)
            if result.degraded:
                report.degraded = True
            report.disagreements.extend(result.disagreements)

        return report
