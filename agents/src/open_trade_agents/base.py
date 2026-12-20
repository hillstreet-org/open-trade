"""Agent base class and the five-step pipeline.

Every agent runs the same pipeline, so behaviour is uniform and observable:

1. **Context pack** - the orchestrator hands over facts computed by code.
2. **Versioned prompt** - ``prompt_version`` is recorded with every result, so a
   change in behaviour is attributable to a specific prompt revision.
3. **Model call** - a ``Narrator`` turns facts into prose. The default is
   deterministic; an LLM narrator can be injected.
4. **Validate** - required facts must be present, and any numbers the narrator
   claims are reconciled against the pack. The engine always wins.
5. **Repair once, then degrade** - one retry with the validation errors appended
   to the prompt; if it still fails, fall back to a deterministic template and
   mark the result ``degraded``. A degraded result is still honest.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any, Protocol

from .contract import AgentResult, ContextPack, reconcile_numbers, strip_placeholders

logger = logging.getLogger(__name__)


class Narrator(Protocol):
    """Turns a context pack into prose plus any numeric claims it makes."""

    name: str

    def narrate(
        self, *, agent: str, prompt_version: str, pack: ContextPack, repair: str = ""
    ) -> tuple[str, dict[str, Any]]: ...


class DeterministicNarrator:
    """Default narrator: no model, no network, same output for same input.

    It returns no numeric claims, so it can never disagree with the engine. That
    is deliberate - the deterministic path is the safe floor the system degrades
    to, and it must be incapable of inventing a number.
    """

    name = "deterministic"

    def narrate(
        self, *, agent: str, prompt_version: str, pack: ContextPack, repair: str = ""
    ) -> tuple[str, dict[str, Any]]:
        return "", {}


class Agent:
    """Base class for every specialist agent."""

    name: str = "agent"
    prompt_version: str = "v1"
    required_facts: tuple[str, ...] = ()
    #: Which orchestrator input this agent consumes. Subclasses set it so the
    #: orchestrator can route inputs by declaration rather than by exact class.
    input_key: str = ""

    def __init__(self, narrator: Narrator | None = None) -> None:
        self.narrator = narrator or DeterministicNarrator()

    # -- validation --------------------------------------------------------

    def validate(self, pack: ContextPack) -> list[str]:
        """Return a list of problems; empty means the pack is usable."""
        problems: list[str] = []
        for key in self.required_facts:
            if key not in pack.facts:
                problems.append(f"missing required fact: {key}")
        return problems

    # -- the pipeline ------------------------------------------------------

    def run(self, pack: ContextPack) -> AgentResult:
        problems = self.validate(pack)
        if problems:
            # A pack that is missing facts cannot be narrated honestly. Degrade
            # immediately rather than let a model fill the gap with invention.
            return AgentResult(
                agent=self.name,
                summary=(
                    f"{self.name} could not run: " + "; ".join(problems) + ". "
                    "No narrative was produced."
                ),
                citations=sorted(pack.facts),
                confidence=Decimal("0"),
                degraded=True,
                model=self.narrator.name,
            )

        summary, claimed = self._call_narrator(pack, repair="")
        accepted, disagreements = reconcile_numbers(claimed, pack)

        if disagreements:
            # Repair once: tell the narrator exactly what it got wrong.
            repair = "; ".join(
                f"{d['key']}: you said {d['claimed']}, engine says {d['engine']}"
                for d in disagreements
            )
            logger.info("%s disagreed with the engine, repairing once: %s", self.name, repair)
            summary2, claimed2 = self._call_narrator(pack, repair=repair)
            accepted2, disagreements2 = reconcile_numbers(claimed2, pack)
            if not disagreements2:
                summary, disagreements = summary2, []
            else:
                # Still wrong: discard the model's numbers entirely and use the
                # deterministic template. The engine's values are what get shown.
                summary = self.narrate(pack)
                disagreements = disagreements2
                return AgentResult(
                    agent=self.name,
                    summary=summary,
                    citations=sorted(pack.facts),
                    confidence=Decimal("0"),
                    degraded=True,
                    disagreements=disagreements,
                    model=self.narrator.name,
                )

        if not summary:
            summary = self.narrate(pack)

        # Final safety net: whatever path produced this text (model, repair,
        # deterministic template), a missing fact must never surface as the
        # literal word "None".
        summary = strip_placeholders(summary)

        return AgentResult(
            agent=self.name,
            summary=summary,
            citations=sorted(pack.facts),
            confidence=self._confidence(pack),
            degraded=False,
            disagreements=disagreements,
            model=self.narrator.name,
        )

    def _call_narrator(self, pack: ContextPack, *, repair: str) -> tuple[str, dict[str, Any]]:
        try:
            summary, claimed = self.narrator.narrate(
                agent=self.name,
                prompt_version=self.prompt_version,
                pack=pack,
                repair=repair,
            )
        except Exception as exc:  # noqa: BLE001 - a narrator failure must not crash a cycle
            logger.warning("%s narrator failed: %s", self.name, exc)
            return "", {}
        if not summary:
            summary = self.narrate(pack)
        return summary, claimed or {}

    def _confidence(self, pack: ContextPack) -> Decimal:
        """Confidence is derived from data quality, never asserted by a model."""
        quality = str(pack.get("data_quality", "ok")).lower()
        if quality in {"ok", "good", "live"}:
            return Decimal("0.9")
        if quality in {"degraded", "stale"}:
            return Decimal("0.5")
        return Decimal("0.2")

    # -- deterministic template -------------------------------------------

    def narrate(self, pack: ContextPack) -> str:
        """Deterministic fallback narrative. Subclasses override."""
        return f"{self.name}: " + ", ".join(
            f"{k}={v.value}" for k, v in sorted(pack.facts.items())
        )
