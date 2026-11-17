"""Skills registry: reusable, versioned procedures an agent can load.

A "skill" here is not a tool. A tool *does* something (fetch a price, read a
table). A skill is a **procedure** - a named, versioned block of instructions
that tells an agent *how* to approach a class of problem, plus the tools it is
allowed to use while doing so.

Why a registry rather than a giant system prompt
------------------------------------------------
A single prompt that covers every procedure is long, contradictory and
expensive. A registry lets the runtime load only the two or three procedures
relevant to the current task, which keeps the prompt short and the behaviour
focused. It also makes each procedure independently versioned, so when a
procedure changes you can attribute a behaviour change to a specific revision.

Matching
--------
:meth:`SkillRegistry.match` scores skills against a task description using
declared triggers (exact phrases and keywords) plus tag overlap. It is
deterministic and explainable: you can always say *why* a skill was selected.
An optional model-assisted selector exists for ambiguous cases, but the default
path never calls a model to decide what to load.

Safety
------
A skill declares ``allowed_tools``. The runtime intersects that with the tool
gateway's own policy, so a skill cannot widen an agent's permissions - it can
only narrow them. A skill that declares a live-trading tool is rejected at
registration time, not at call time.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from .knowledge import tokenize

__all__ = [
    "Skill",
    "SkillMatch",
    "SkillRegistry",
    "SkillValidationError",
    "FORBIDDEN_TOOL_PREFIXES",
    "validate_skill",
]

#: Any tool whose name starts with one of these can never be granted to a skill.
#: This is the second of the three independent paper-only layers: the tool
#: gateway refuses to register such a tool at all, and this refuses to let a
#: skill reference one even if it somehow got registered.
FORBIDDEN_TOOL_PREFIXES: tuple[str, ...] = (
    "live.",
    "exchange.",
    "order.place",
    "order.cancel",
    "withdraw",
    "transfer.funds",
)


class SkillValidationError(ValueError):
    """A skill definition is malformed or unsafe."""


@dataclass(frozen=True, slots=True)
class Skill:
    """A versioned procedure.

    ``body`` is the instruction text injected into the prompt. ``triggers`` are
    phrases that indicate the skill applies. ``allowed_tools`` narrows the tool
    set; an empty tuple means "no tools", not "all tools".
    """

    slug: str
    name: str
    version: int
    body: str
    description: str = ""
    triggers: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    allowed_tools: tuple[str, ...] = ()
    agents: tuple[str, ...] = ()
    enabled: bool = True
    priority: int = 0

    def __post_init__(self) -> None:
        validate_skill(self)

    @property
    def revision(self) -> str:
        """Content-addressed revision, so a body edit is always visible."""
        basis = f"{self.slug}|{self.version}|{self.body}"
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:12]

    @property
    def citation(self) -> str:
        return f"skill:{self.slug}@v{self.version}"

    def applies_to(self, agent: str) -> bool:
        return not self.agents or agent in self.agents

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "version": self.version,
            "revision": self.revision,
            "description": self.description,
            "triggers": list(self.triggers),
            "tags": list(self.tags),
            "allowed_tools": list(self.allowed_tools),
            "agents": list(self.agents),
            "enabled": self.enabled,
            "priority": self.priority,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "Skill":
        def _tuple(value: Any) -> tuple[str, ...]:
            if not value:
                return ()
            if isinstance(value, str):
                return tuple(v.strip() for v in value.split(",") if v.strip())
            return tuple(str(v) for v in value)

        return cls(
            slug=str(row["slug"]),
            name=str(row.get("name") or row["slug"]),
            version=int(row.get("version") or 1),
            body=str(row["body"]),
            description=str(row.get("description") or ""),
            triggers=_tuple(row.get("triggers")),
            tags=_tuple(row.get("tags")),
            allowed_tools=_tuple(row.get("allowed_tools")),
            agents=_tuple(row.get("agents")),
            enabled=bool(row.get("enabled", True)),
            priority=int(row.get("priority") or 0),
        )


def validate_skill(skill: Skill) -> None:
    """Reject a skill that is malformed or that reaches for live trading."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,63}", skill.slug):
        raise SkillValidationError(
            f"skill slug {skill.slug!r} must be lowercase alphanumeric with . _ -"
        )
    if skill.version < 1:
        raise SkillValidationError(f"skill {skill.slug!r} version must be >= 1")
    if not skill.body.strip():
        raise SkillValidationError(f"skill {skill.slug!r} has an empty body")
    for tool in skill.allowed_tools:
        lowered = tool.lower()
        for prefix in FORBIDDEN_TOOL_PREFIXES:
            if lowered.startswith(prefix):
                raise SkillValidationError(
                    f"skill {skill.slug!r} requests forbidden tool {tool!r}; "
                    "live trading tools can never be granted to a skill"
                )


@dataclass(frozen=True, slots=True)
class SkillMatch:
    """A selected skill plus the reason it was selected."""

    skill: Skill
    score: float
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.skill.slug,
            "version": self.skill.version,
            "revision": self.skill.revision,
            "score": round(self.score, 4),
            "reasons": list(self.reasons),
        }


class SkillRegistry:
    """Holds skills and selects the ones relevant to a task.

    Selection is deterministic: trigger phrase hits weigh most, then keyword
    overlap, then tag overlap, then the declared priority as a tie-breaker.
    """

    def __init__(self, skills: Iterable[Skill | Mapping[str, Any]] = ()) -> None:
        self._skills: dict[str, Skill] = {}
        for skill in skills:
            self.register(skill)

    # -- construction ------------------------------------------------------

    def register(self, skill: Skill | Mapping[str, Any]) -> Skill:
        """Add or replace a skill. Replacing bumps nothing - version is explicit."""
        obj = skill if isinstance(skill, Skill) else Skill.from_row(skill)
        self._skills[obj.slug] = obj
        return obj

    def extend(self, skills: Iterable[Skill | Mapping[str, Any]]) -> None:
        for skill in skills:
            self.register(skill)

    # -- inspection --------------------------------------------------------

    def __len__(self) -> int:
        return len(self._skills)

    def get(self, slug: str) -> Skill | None:
        return self._skills.get(slug)

    def all(self) -> list[Skill]:
        return [self._skills[s] for s in sorted(self._skills)]

    def enabled(self) -> list[Skill]:
        return [s for s in self.all() if s.enabled]

    def stats(self) -> dict[str, Any]:
        skills = self.all()
        return {
            "skills": len(skills),
            "enabled": sum(1 for s in skills if s.enabled),
            "versions": {s.slug: s.version for s in skills},
        }

    # -- selection ---------------------------------------------------------

    def match(
        self,
        task: str,
        *,
        agent: str | None = None,
        limit: int = 3,
        min_score: float = 0.15,
    ) -> list[SkillMatch]:
        """Return the skills that apply to ``task``, best first.

        A skill with no triggers and no tags is never auto-selected - it must be
        requested by slug. That prevents a catch-all skill from silently
        dominating every prompt.
        """
        task_lower = task.lower()
        task_tokens = set(tokenize(task))
        matches: list[SkillMatch] = []

        for skill in self.enabled():
            if agent and not skill.applies_to(agent):
                continue
            if not skill.triggers and not skill.tags:
                continue

            score = 0.0
            reasons: list[str] = []

            for trigger in skill.triggers:
                trigger_lower = trigger.lower().strip()
                if not trigger_lower:
                    continue
                if trigger_lower in task_lower:
                    # A multi-word phrase is a much stronger signal than a word.
                    weight = 0.6 if " " in trigger_lower else 0.35
                    score += weight
                    reasons.append(f"trigger:{trigger}")

            if skill.tags:
                tag_hits = task_tokens & {t.lower() for t in skill.tags}
                if tag_hits:
                    score += 0.2 * len(tag_hits)
                    reasons.append("tags:" + ",".join(sorted(tag_hits)))

            if skill.description:
                desc_tokens = set(tokenize(skill.description))
                overlap = task_tokens & desc_tokens
                if overlap:
                    score += 0.1 * min(len(overlap), 3)
                    reasons.append("description-overlap")

            if score <= 0:
                continue
            # Priority is a tie-breaker only; it cannot rescue an irrelevant skill.
            score += min(skill.priority, 10) * 0.001
            if score < min_score:
                continue
            matches.append(SkillMatch(skill=skill, score=score, reasons=tuple(reasons)))

        matches.sort(key=lambda m: (-m.score, m.skill.slug))
        return matches[: max(0, limit)]

    def prompt_block(self, matches: Sequence[SkillMatch], *, max_chars: int = 3000) -> str:
        """Render selected skills as a prompt section."""
        if not matches:
            return ""
        parts: list[str] = []
        used = 0
        for match in matches:
            skill = match.skill
            header = f"### {skill.name} ({skill.citation})"
            body = skill.body.strip()
            if skill.allowed_tools:
                body += "\nAllowed tools: " + ", ".join(skill.allowed_tools)
            entry = f"{header}\n{body}"
            if used + len(entry) > max_chars:
                break
            parts.append(entry)
            used += len(entry)
        return "\n\n".join(parts)

    def allowed_tools(self, matches: Sequence[SkillMatch]) -> set[str] | None:
        """The union of tools the selected skills permit.

        Returns ``None`` when no skill constrains tools, so the caller can
        distinguish "no restriction" from "no tools allowed".
        """
        if not matches:
            return None
        tools: set[str] = set()
        for match in matches:
            tools.update(match.skill.allowed_tools)
        return tools
