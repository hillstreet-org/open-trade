"""The agent/engine contract.

The single rule this package exists to enforce:

    **An agent may describe a deterministic object, but it may never define one.**

Every number an agent talks about must already exist in a ``ContextPack`` that
was computed by code (the simulation engine, the market-data layer, the risk
engine). The model's job is narrative, judgement and explanation - never
arithmetic. If a model returns a number that does not match the engine's value,
the engine wins and the model's value is discarded, with the disagreement
recorded so it is visible rather than silent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping


class ContractViolation(RuntimeError):
    """Raised when an agent tries to define a deterministic value."""


@dataclass(frozen=True, slots=True)
class Fact:
    """One deterministic value, produced by code, that an agent may cite."""

    key: str
    value: Any
    unit: str = ""
    source: str = "engine"

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "value": self.value, "unit": self.unit, "source": self.source}


@dataclass(slots=True)
class ContextPack:
    """The narrowed, read-only view an agent is allowed to see.

    Built by the orchestrator from deterministic sources. An agent cannot add to
    it, and cannot read anything that is not in it.
    """

    agent: str
    facts: dict[str, Fact] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def add(self, key: str, value: Any, *, unit: str = "", source: str = "engine") -> Fact:
        fact = Fact(key=key, value=value, unit=unit, source=source)
        self.facts[key] = fact
        return fact

    def get(self, key: str, default: Any = None) -> Any:
        fact = self.facts.get(key)
        return fact.value if fact is not None else default

    def numeric(self, key: str) -> Decimal | None:
        value = self.get(key)
        if value is None:
            return None
        try:
            return Decimal(str(value))
        except (InvalidOperation, ValueError):
            return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "facts": {k: v.to_dict() for k, v in self.facts.items()},
            "notes": list(self.notes),
        }


@dataclass(slots=True)
class AgentResult:
    """What an agent returns: narrative plus citations, never new numbers."""

    agent: str
    summary: str
    citations: list[str] = field(default_factory=list)
    confidence: Decimal = Decimal("0")
    degraded: bool = False
    disagreements: list[dict[str, Any]] = field(default_factory=list)
    model: str = "deterministic"

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "summary": self.summary,
            "citations": list(self.citations),
            "confidence": str(self.confidence),
            "degraded": self.degraded,
            "disagreements": list(self.disagreements),
            "model": self.model,
        }


def reconcile_numbers(
    claimed: Mapping[str, Any],
    pack: ContextPack,
    *,
    tolerance: Decimal = Decimal("0.0001"),
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compare model-claimed numbers against the engine's facts.

    Returns ``(accepted, disagreements)``. ``accepted`` contains only the claims
    that match a fact within ``tolerance``; every mismatch is reported with both
    values so the caller can log it. The engine value is authoritative - callers
    must use ``pack`` for any number they display, never ``accepted``.
    """
    accepted: dict[str, Any] = {}
    disagreements: list[dict[str, Any]] = []

    for key, raw in claimed.items():
        fact = pack.facts.get(key)
        if fact is None:
            disagreements.append(
                {
                    "key": key,
                    "claimed": str(raw),
                    "engine": None,
                    "reason": "no such fact in the context pack; claim discarded",
                }
            )
            continue
        try:
            claimed_dec = Decimal(str(raw))
            engine_dec = Decimal(str(fact.value))
        except (InvalidOperation, ValueError):
            disagreements.append(
                {
                    "key": key,
                    "claimed": str(raw),
                    "engine": str(fact.value),
                    "reason": "non-numeric claim for a numeric fact; discarded",
                }
            )
            continue
        if abs(claimed_dec - engine_dec) <= tolerance:
            accepted[key] = fact.value
        else:
            disagreements.append(
                {
                    "key": key,
                    "claimed": str(claimed_dec),
                    "engine": str(engine_dec),
                    "reason": "model disagreed with the engine; engine value kept",
                }
            )

    return accepted, disagreements
