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
import re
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

    def has(self, key: str) -> bool:
        """Whether the engine actually supplied this fact.

        Templates use this to omit an optional figure entirely rather than
        interpolate ``None`` into a sentence an operator will read.
        """
        fact = self.facts.get(key)
        return fact is not None and fact.value is not None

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


#: A model asked to fill a template will happily write the literal string
#: ``None`` (or ``null``/``NaN``) where a fact it does not have should go.
#: That is not a number, but it reads as one and it is not something an
#: operator should ever see in a report. These patterns remove the whole
#: clause that carries the placeholder rather than leaving a dangling
#: "Sharpe , win rate %".
_PLACEHOLDER = r"(?:None|null|NaN|undefined|N/A|n/a)"
#: ``(None)`` / ``( null )`` - a parenthesised placeholder is dropped whole.
_PAREN_PLACEHOLDER_RE = re.compile(r"\s*\(\s*" + _PLACEHOLDER + r"\s*\)", re.IGNORECASE)
#: ``(None PHP at None PHP/USDT)`` - a parenthetical that carries a placeholder
#: and no real digit is noise; drop the whole group.
_PAREN_NOISY_RE = re.compile(
    r"\s*\((?=[^)]*" + _PLACEHOLDER + r")(?![^)]*\d)[^)]*\)", re.IGNORECASE
)
#: ``None%`` / ``None PHP`` - a placeholder with a unit glued on.
_PLACEHOLDER_UNIT_RE = re.compile(
    r"\b" + _PLACEHOLDER + r"\s*(?:%|[A-Z]{2,6}(?:/[A-Z]{2,6})?)?", re.IGNORECASE
)
#: ``Sharpe ratio: None`` - a label whose only value is a placeholder is
#: dropped with its label, up to the next clause delimiter.
_LABEL_PLACEHOLDER_RE = re.compile(
    r"(?:^|(?<=[.;,]))\s*[A-Za-z][A-Za-z0-9 _/%-]{0,40}?\s*[:=]\s*"
    + _PLACEHOLDER
    + r"\s*[.;,]?",
    re.IGNORECASE,
)
#: ``the win rate is None`` - a copula clause whose value is a placeholder.
_COPULA_PLACEHOLDER_RE = re.compile(
    r"(?:^|(?<=[.;,]))\s*(?:and|but|or)?\s*[A-Za-z][A-Za-z0-9 _/%-]{0,60}?\s+"
    r"(?:is|are|was|were|remains?)\s+"
    + _PLACEHOLDER
    + r"\b\s*[.;,]?",
    re.IGNORECASE,
)
#: ``volatility None`` - a label followed by a bare placeholder, no colon.
_LABEL_SPACE_PLACEHOLDER_RE = re.compile(
    r"(?:^|(?<=[.;,]))\s*[A-Za-z][A-Za-z0-9 _/%-]{0,40}?\s+"
    + _PLACEHOLDER
    + r"\b\s*[.;,]?",
    re.IGNORECASE,
)
#: Any placeholder left over, standing on its own.
_BARE_PLACEHOLDER_RE = re.compile(r"\b" + _PLACEHOLDER + r"\b", re.IGNORECASE)


def strip_placeholders(text: str) -> str:
    """Remove ``None``/``null``/``NaN`` artefacts from model prose.

    A missing fact must read as *absent*, not as the word "None". Parenthesised
    placeholders and ``label: None`` pairs are dropped whole; any remaining bare
    placeholder is removed in place. Numbers adjacent to a placeholder are never
    touched - ``10500.00 USD (None)`` becomes ``10500.00 USD``, not ``10500``.
    """
    if not text:
        return text
    cleaned = _PAREN_PLACEHOLDER_RE.sub("", text)
    cleaned = _PAREN_NOISY_RE.sub("", cleaned)
    cleaned = _COPULA_PLACEHOLDER_RE.sub(" ", cleaned)
    cleaned = _LABEL_PLACEHOLDER_RE.sub(" ", cleaned)
    cleaned = _LABEL_SPACE_PLACEHOLDER_RE.sub(" ", cleaned)
    cleaned = _PLACEHOLDER_UNIT_RE.sub("", cleaned)
    cleaned = re.sub(r"\s+([,.;:])", r"\1", cleaned)
    cleaned = re.sub(r"([,;:])\s*([,.;:])", r"\2", cleaned)
    # An orphaned unit left behind by a removed placeholder ("... . %.").
    cleaned = re.sub(r"(?:^|(?<=[.;,]))\s*%+\s*(?=[.;,]|$)", "", cleaned)
    # A removed placeholder can leave a sentence ending in a copula or a
    # conjunction ("... and the win rate is."). Drop that dangling tail.
    cleaned = re.sub(
        r"(?:\s+(?:and|or|but|with|is|was|are|were|of|at|to|the|a|an|"
        r"ratio|rate|value|level|figure))+\.?\s*$",
        ".",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    cleaned = re.sub(r"\.{2,}", ".", cleaned)
    cleaned = re.sub(r"\s+([,.;:])", r"\1", cleaned)
    return cleaned
