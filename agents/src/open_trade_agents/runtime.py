"""The agent runtime: one run, end to end.

This is where the pieces meet. A run is:

1. **Assemble** - load the provider, the knowledge base, memory, skills and the
   tool gateway for this agent.
2. **Retrieve** - search the knowledge base and recall memory *before* the model
   is called, so the model is grounded rather than guessing.
3. **Select skills** - match the task against the registry and load only the
   procedures that apply.
4. **Narrate** - call the model with a prompt that contains the engine's facts,
   the retrieved passages, the recalled memories and the selected skills.
5. **Validate** - the contract layer reconciles every number the model claimed
   against the context pack. The engine wins; disagreements are recorded.
6. **Persist** - write the episodic memory, the tool audit and the run record.

The prompt is the interesting part. It is built to make invention *hard*:

* every fact is presented as ``key = value (unit)`` with an explicit
  "these are the only numbers you may use" instruction;
* retrieved passages are cited inline so the model can attribute;
* the model is asked for JSON with a ``claims`` object, which makes its numeric
  assertions machine-checkable instead of buried in prose;
* the paper-only rule is restated in the system prompt on every call, not just
  once at startup.

A model that ignores all of that still cannot do damage: the contract layer
discards its numbers, and the tool gateway refuses live-trading tools. The
prompt is the first line of defence, not the only one.
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Mapping, Sequence

from .base import Agent
from .contract import AgentResult, ContextPack, strip_placeholders
from .improve import RunEvidence, SelfImprovementAnalyzer
from .knowledge import KnowledgeBase
from .memory import Memory
from .providers import ProviderAdapter, ProviderError, ProviderRegistry
from .skills import SkillMatch, SkillRegistry
from .tools import ToolGateway, ToolInvocation

logger = logging.getLogger(__name__)

__all__ = [
    "LLMNarrator",
    "AgentRuntime",
    "RunOutcome",
    "RuntimeConfig",
    "SYSTEM_PROMPT",
    "PAPER_ONLY_CLAUSE",
    "build_prompt",
    "parse_model_json",
    "strip_placeholders",
]

#: Restated on every single call. A model that only reads the system prompt
#: still learns the two rules that matter.
PAPER_ONLY_CLAUSE = (
    "PAPER TRADING ONLY. You have no ability to place, modify or cancel a real order, "
    "and no access to exchange credentials. Never suggest that you have done so, and "
    "never claim an order was executed on a live exchange. All trading is simulated."
)

SYSTEM_PROMPT = f"""You are a specialist analyst inside Open Trade, a paper-trading research platform.

THE ONE RULE YOU MUST NEVER BREAK:
An agent may DESCRIBE a deterministic object, but may never DEFINE one.
Every number you write must be copied verbatim from the FACTS block below.
You must not compute, estimate, extrapolate, average, sum, or restate a number
that is not already in FACTS. If a number you want is not in FACTS, say that it
is unavailable - do not derive it.

{PAPER_ONLY_CLAUSE}

You may use the RETRIEVED KNOWLEDGE passages to explain and contextualise.
Cite them by their bracketed id (e.g. kb:risk-policy#2) when you rely on one.
You may use RECALLED MEMORY to note what happened before; treat it as context,
not as a source of current numbers.

Respond with a single JSON object and nothing else:
{{
  "summary": "<2-5 sentences of analysis, no invented numbers>",
  "claims": {{ "<fact_key>": <number you copied from FACTS> }},
  "citations": ["kb:...", "skill:..."],
  "confidence": <0.0-1.0>,
  "notes": "<optional: what you could not determine, and why>"
}}

If you cannot answer honestly from FACTS, set "summary" to a plain statement of
what is missing. An honest gap is always better than a plausible invention."""


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------


def _format_facts(pack: ContextPack) -> str:
    if not pack.facts:
        return "(no facts supplied)"
    lines: list[str] = []
    for key in sorted(pack.facts):
        fact = pack.facts[key]
        unit = f" {fact.unit}" if fact.unit else ""
        lines.append(f"- {key} = {fact.value}{unit}   [source: {fact.source}]")
    return "\n".join(lines)


def build_prompt(
    *,
    agent: str,
    pack: ContextPack,
    knowledge_block: str = "",
    memory_block: str = "",
    skills_block: str = "",
    repair: str = "",
) -> str:
    """Assemble the user message for one model call.

    Sections are ordered by how much they constrain the answer: facts first
    (hard constraints), then skills (procedure), then knowledge (evidence), then
    memory (context). A model reading top-down hits the rules before the
    material it might otherwise improvise from.
    """
    parts: list[str] = [
        f"AGENT: {agent}",
        "",
        "FACTS (the only numbers you may use):",
        _format_facts(pack),
    ]

    if skills_block:
        parts += ["", "PROCEDURES (follow these):", skills_block]
    if knowledge_block:
        parts += ["", "RETRIEVED KNOWLEDGE (cite by id):", knowledge_block]
    if memory_block:
        parts += ["", "RECALLED MEMORY (context only, not current numbers):", memory_block]
    if pack.notes:
        parts += ["", "NOTES FROM THE ENGINE:", "\n".join(f"- {n}" for n in pack.notes)]
    if repair:
        parts += [
            "",
            "CORRECTION REQUIRED - your previous answer violated the contract:",
            repair,
            "Rewrite it using only the FACTS above.",
        ]

    parts += ["", "Return the JSON object now."]
    return "\n".join(parts)


_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)

def parse_model_json(text: str) -> dict[str, Any]:
    """Extract the JSON object from a model response.

    Models wrap JSON in fences, prepend "Here is the analysis:", or emit a bare
    object. All three are handled; anything else returns an empty dict so the
    caller degrades rather than crashing.
    """
    if not text:
        return {}
    candidate = text.strip()

    fenced = _JSON_BLOCK_RE.search(candidate)
    if fenced:
        candidate = fenced.group(1)
    else:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start != -1 and end > start:
            candidate = candidate[start : end + 1]

    try:
        parsed = json.loads(candidate)
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


# ---------------------------------------------------------------------------
# The LLM narrator
# ---------------------------------------------------------------------------


class LLMNarrator:
    """A :class:`Narrator` backed by a real provider.

    It implements the same protocol as ``DeterministicNarrator``, so every
    existing agent works with it unchanged. That is the payoff of having put the
    narrator behind an interface in the first place.

    Retrieval and memory recall happen here rather than in the agent, because
    they are cross-cutting: every agent benefits, and no agent should have to
    know how the corpus is indexed.
    """

    name = "llm"

    def __init__(
        self,
        adapter: ProviderAdapter,
        *,
        model: str | None = None,
        knowledge: KnowledgeBase | None = None,
        memory: Memory | None = None,
        skills: SkillRegistry | None = None,
        temperature: float = 0.0,
        max_tokens: int = 900,
        timeout: float = 45.0,
        knowledge_limit: int = 4,
        memory_limit: int = 3,
        skill_limit: int = 2,
        on_call: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.adapter = adapter
        self.model = model or adapter.provider.default_model()
        self.knowledge = knowledge
        self.memory = memory
        self.skills = skills
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.knowledge_limit = knowledge_limit
        self.memory_limit = memory_limit
        self.skill_limit = skill_limit
        self.on_call = on_call
        self.calls: list[dict[str, Any]] = []

    # -- retrieval ---------------------------------------------------------

    def _query_for(self, agent: str, pack: ContextPack) -> str:
        """Build a retrieval query from the agent name and its fact keys.

        Using the fact *keys* rather than their values keeps the query stable
        across runs, so retrieval does not drift just because a price moved.
        """
        keys = " ".join(sorted(pack.facts))
        return f"{agent} {keys}".strip()

    def _gather(self, agent: str, pack: ContextPack) -> tuple[str, str, str, list[str], list[SkillMatch]]:
        query = self._query_for(agent, pack)

        knowledge_block, kb_citations = ("", [])
        if self.knowledge is not None:
            knowledge_block, kb_citations = self.knowledge.context_block(
                query, limit=self.knowledge_limit
            )

        memory_block = ""
        if self.memory is not None:
            memory_block, _ids = self.memory.recall_block(
                query, agent=agent, limit=self.memory_limit
            )

        skills_block = ""
        matches: list[SkillMatch] = []
        if self.skills is not None:
            matches = self.skills.match(query, agent=agent, limit=self.skill_limit)
            skills_block = self.skills.prompt_block(matches)

        return knowledge_block, memory_block, skills_block, kb_citations, matches

    # -- the protocol ------------------------------------------------------

    def narrate(
        self, *, agent: str, prompt_version: str, pack: ContextPack, repair: str = ""
    ) -> tuple[str, dict[str, Any]]:
        knowledge_block, memory_block, skills_block, kb_citations, matches = self._gather(
            agent, pack
        )
        user_prompt = build_prompt(
            agent=agent,
            pack=pack,
            knowledge_block=knowledge_block,
            memory_block=memory_block,
            skills_block=skills_block,
            repair=repair,
        )

        started = time.monotonic()
        try:
            raw = self.adapter.chat(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                timeout=self.timeout,
            )
        except ProviderError as exc:
            # A provider failure is not a crash: the agent degrades to its
            # deterministic template, which is honest and still useful.
            logger.warning("narrator provider error for %s: %s", agent, exc)
            self._record_call(agent, prompt_version, started, ok=False, error=str(exc))
            return "", {}

        parsed = parse_model_json(raw)
        summary = strip_placeholders(str(parsed.get("summary") or "").strip())
        if not summary:
            # Every sentence was a placeholder, or the model returned nothing
            # usable. An empty narrative is worse than the deterministic one,
            # so signal "no narrative" and let the caller fall back.
            self._record_call(agent, prompt_version, started, ok=False, error="empty summary")
            return "", {}
        claims = parsed.get("claims") or {}
        if not isinstance(claims, Mapping):
            claims = {}

        # Merge the model's own citations with the ones retrieval actually
        # supplied, so a hallucinated citation cannot be the only one present.
        model_citations = parsed.get("citations") or []
        if isinstance(model_citations, str):
            model_citations = [model_citations]
        allowed = set(kb_citations) | {m.skill.citation for m in matches}
        citations = [c for c in model_citations if str(c) in allowed]

        self._record_call(
            agent,
            prompt_version,
            started,
            ok=True,
            citations=citations,
            skills=[m.skill.slug for m in matches],
            claims=dict(claims),
        )
        return summary, dict(claims)

    def _record_call(
        self,
        agent: str,
        prompt_version: str,
        started: float,
        *,
        ok: bool,
        error: str | None = None,
        citations: Sequence[str] = (),
        skills: Sequence[str] = (),
        claims: Mapping[str, Any] | None = None,
    ) -> None:
        record = {
            "agent": agent,
            "prompt_version": prompt_version,
            "model": self.model,
            "provider": self.adapter.provider.record.id,
            "ok": ok,
            "error": error,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "citations": list(citations),
            "skills": list(skills),
            "claims": dict(claims or {}),
            "at": datetime.now(timezone.utc).isoformat(),
        }
        self.calls.append(record)
        if self.on_call is not None:
            try:
                self.on_call(record)
            except Exception:  # noqa: BLE001
                logger.warning("narrator on_call hook failed", exc_info=True)


# ---------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class RuntimeConfig:
    """Knobs for one runtime. Defaults are the conservative ones."""

    temperature: float = 0.0
    max_tokens: int = 900
    timeout: float = 45.0
    knowledge_limit: int = 4
    memory_limit: int = 3
    skill_limit: int = 2
    #: When True, a provider failure degrades to the deterministic template.
    #: When False, the run raises. Production wants True.
    degrade_on_provider_error: bool = True


@dataclass(slots=True)
class RunOutcome:
    """Everything one run produced, ready to be persisted."""

    run_id: str
    agent: str
    result: AgentResult
    evidence: RunEvidence
    tool_invocations: list[ToolInvocation] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    citations: list[str] = field(default_factory=list)
    provider_id: str | None = None
    model: str = "deterministic"
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "agent": self.agent,
            "result": self.result.to_dict(),
            "evidence": self.evidence.to_dict(),
            "tool_invocations": [i.to_dict() for i in self.tool_invocations],
            "skills": list(self.skills),
            "citations": list(self.citations),
            "provider_id": self.provider_id,
            "model": self.model,
            "started_at": self.started_at.isoformat(),
            "duration_ms": self.duration_ms,
        }


class AgentRuntime:
    """Runs one agent, with everything it needs wired in.

    The runtime is deliberately explicit about its dependencies: you pass a
    provider registry, a knowledge base, a memory, a skill registry and a tool
    gateway. Nothing is a global, so a test can construct a runtime with fakes
    and a production process can construct one with real ones, and the code path
    is identical.
    """

    def __init__(
        self,
        *,
        providers: ProviderRegistry,
        knowledge: KnowledgeBase | None = None,
        memory: Memory | None = None,
        skills: SkillRegistry | None = None,
        tools: ToolGateway | None = None,
        config: RuntimeConfig | None = None,
        analyzer: SelfImprovementAnalyzer | None = None,
        provider_id: str | None = None,
        model: str | None = None,
        app_url: str | None = None,
    ) -> None:
        self.providers = providers
        self.knowledge = knowledge or KnowledgeBase()
        self.memory = memory or Memory()
        self.skills = skills or SkillRegistry()
        self.tools = tools or ToolGateway()
        self.config = config or RuntimeConfig()
        self.analyzer = analyzer or SelfImprovementAnalyzer()
        self.provider_id = provider_id
        self.model = model
        self.app_url = app_url
        self._narrator: LLMNarrator | None = None
        self._narrator_error: str | None = None

    # -- narrator lifecycle ------------------------------------------------

    def narrator(self) -> LLMNarrator | None:
        """Resolve the LLM narrator once per runtime, or ``None`` if unavailable.

        A missing provider is not fatal: the runtime falls back to the
        deterministic narrator and the run is marked degraded. That is the
        correct behaviour for a system that must keep producing honest output
        when a vendor is down.
        """
        if self._narrator is not None or self._narrator_error is not None:
            return self._narrator
        try:
            adapter = self.providers.adapter(self.provider_id, app_url=self.app_url)
        except ProviderError as exc:
            self._narrator_error = str(exc)
            logger.info("no LLM narrator available: %s", exc)
            return None
        self._narrator = LLMNarrator(
            adapter,
            model=self.model,
            knowledge=self.knowledge,
            memory=self.memory,
            skills=self.skills,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
            timeout=self.config.timeout,
            knowledge_limit=self.config.knowledge_limit,
            memory_limit=self.config.memory_limit,
            skill_limit=self.config.skill_limit,
        )
        return self._narrator

    @property
    def narrator_status(self) -> dict[str, Any]:
        if self._narrator is not None:
            return {
                "mode": "llm",
                "provider": self._narrator.adapter.provider.record.id,
                "model": self._narrator.model,
            }
        return {"mode": "deterministic", "reason": self._narrator_error or "not resolved"}

    # -- the run -----------------------------------------------------------

    def run(
        self,
        agent: Agent,
        pack: ContextPack,
        *,
        run_id: str | None = None,
        user_id: str | None = None,
        task: str | None = None,
        outcome: str = "unknown",
        persist: bool = True,
    ) -> RunOutcome:
        """Execute one agent over one context pack.

        ``persist=False`` is for dry runs and tests: it skips the memory write
        but still produces the full :class:`RunOutcome`, so the caller can
        inspect exactly what *would* have been stored.
        """
        run_id = run_id or f"run_{uuid.uuid4().hex[:16]}"
        started_at = datetime.now(timezone.utc)
        started = time.monotonic()

        working = self.memory.begin_run(run_id)
        working.set("agent", agent.name)
        working.set("fact_keys", sorted(pack.facts))

        narrator = self.narrator()
        if narrator is not None:
            agent.narrator = narrator

        # Select skills up front so the run record shows what was loaded even
        # if the model call fails.
        query = task or f"{agent.name} {' '.join(sorted(pack.facts))}"
        matches = self.skills.match(query, agent=agent.name, limit=self.config.skill_limit)
        working.set("allowed_tools", self.skills.allowed_tools(matches))
        working.set("skills", [m.skill.slug for m in matches])

        try:
            result = agent.run(pack)
        except Exception as exc:  # noqa: BLE001 - a run must always produce a record
            logger.exception("agent %s raised during run", agent.name)
            result = AgentResult(
                agent=agent.name,
                summary=f"{agent.name} failed: {type(exc).__name__}: {exc}",
                degraded=True,
                confidence=Decimal("0"),
                model=getattr(agent.narrator, "name", "deterministic"),
            )

        duration_ms = int((time.monotonic() - started) * 1000)

        # Tool audit for this run only.
        invocations = [i for i in self.tools.invocations if i.run_id == run_id]
        tool_failures = sum(1 for i in invocations if not i.ok and not i.refused)
        tool_refusals = sum(1 for i in invocations if i.refused)

        citations = list(result.citations)
        if narrator is not None:
            for call in narrator.calls:
                if call.get("agent") == agent.name:
                    citations.extend(call.get("citations") or [])
        citations = sorted(set(citations))

        evidence = RunEvidence(
            run_id=run_id,
            agent=agent.name,
            started_at=started_at,
            summary=result.summary,
            confidence=float(result.confidence),
            degraded=result.degraded,
            disagreements=len(result.disagreements),
            citations=tuple(citations),
            tool_calls=len(invocations),
            tool_failures=tool_failures,
            tool_refusals=tool_refusals,
            model=result.model,
            prompt_version=agent.prompt_version,
            outcome=outcome,
            duration_ms=duration_ms,
        )

        if persist:
            self.memory.episodic.record_run(
                agent=agent.name,
                run_id=run_id,
                summary=result.summary,
                outcome=outcome,
                confidence=float(result.confidence),
                degraded=result.degraded,
                facts={k: v.value for k, v in pack.facts.items()},
                citations=citations,
                tags=[m.skill.slug for m in matches],
                user_id=user_id,
            )

        self.memory.end_run()

        return RunOutcome(
            run_id=run_id,
            agent=agent.name,
            result=result,
            evidence=evidence,
            tool_invocations=invocations,
            skills=[m.skill.slug for m in matches],
            citations=citations,
            provider_id=(
                narrator.adapter.provider.record.id if narrator is not None else None
            ),
            model=result.model,
            started_at=started_at,
            duration_ms=duration_ms,
        )

    # -- self-improvement --------------------------------------------------

    def review(
        self,
        runs: Sequence[RunEvidence | Mapping[str, Any]],
        **kwargs: Any,
    ):
        """Run the analyzer over a window of runs."""
        return self.analyzer.analyze(runs, **kwargs)

    # -- introspection -----------------------------------------------------

    def describe(self) -> dict[str, Any]:
        """A safe, secret-free description of the runtime's wiring."""
        return {
            "narrator": self.narrator_status,
            "providers": [r.to_dict() for r in self.providers.sorted()],
            "knowledge": self.knowledge.stats(),
            "skills": self.skills.stats(),
            "tools": self.tools.stats(),
            "memory": {
                "episodic": len(self.memory.store.list(kind="episodic", limit=10000)),
                "semantic": len(self.memory.store.list(kind="semantic", limit=10000)),
            },
            "config": {
                "temperature": self.config.temperature,
                "max_tokens": self.config.max_tokens,
                "degrade_on_provider_error": self.config.degrade_on_provider_error,
            },
        }
