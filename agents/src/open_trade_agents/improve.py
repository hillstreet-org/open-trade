"""Self-improvement: the agent reviews its own past runs and records what to change.

This is the part that makes the layer "professional" rather than merely
functional. An agent that never examines its own output is a script with a
language model bolted on. This module closes the loop:

    runs -> evidence -> findings -> proposals -> (human review) -> applied change

The critical design constraint: **the analyzer proposes, it never applies.**
Every finding becomes a row in ``agent_improvements`` with a status of
``proposed``. A human (or a separate, explicitly authorised process) moves it to
``accepted`` and then ``applied``. An agent that can silently rewrite its own
prompt is an agent that can silently remove its own guardrails, so that door is
kept shut by construction, not by convention.

What it looks for
-----------------
The analyzer works on *evidence*, not vibes. Each detector is a small, testable
function over the run history:

``degradation``
    Runs that fell back to the deterministic template. A high rate means the
    model is failing validation, which usually means the prompt or the context
    pack is wrong.

``disagreement``
    Runs where the model's numbers contradicted the engine. Any nonzero rate is
    a prompt problem worth fixing; a rising rate is a regression.

``tool_failure``
    Tools that refuse or error repeatedly. Either the contract is wrong or the
    agent is calling them incorrectly.

``low_confidence``
    Runs that completed but with low confidence, clustered by agent. Signals a
    data-quality problem upstream rather than a model problem.

``repetition``
    The same conclusion reached run after run with no new information. Suggests
    the agent is stuck in a loop and the skill or prompt needs a nudge.

``missing_grounding``
    Runs that produced a narrative with no knowledge-base citations. The agent
    is answering from memory instead of from the corpus.

Each finding carries a severity, the evidence that produced it, and a concrete
proposed change. The proposal is text a human can act on - not an automatic
mutation.
"""

from __future__ import annotations

import hashlib
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

__all__ = [
    "RunEvidence",
    "Finding",
    "ImprovementReport",
    "SelfImprovementAnalyzer",
    "SEVERITY_ORDER",
    "DETECTORS",
]

SEVERITY_ORDER: dict[str, int] = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}

#: Minimum number of runs before a rate-based detector will speak. Below this,
#: a "100% failure rate" is one bad run, not a pattern.
MIN_RUNS_FOR_RATE = 3


@dataclass(slots=True)
class RunEvidence:
    """The flattened record of one run, as the analyzer sees it.

    Built from ``agent_runs`` plus its ``agent_events`` and tool invocations.
    Keeping it a plain dataclass means the detectors are pure functions and can
    be unit-tested without a database.
    """

    run_id: str
    agent: str
    started_at: datetime
    summary: str = ""
    confidence: float = 0.0
    degraded: bool = False
    disagreements: int = 0
    citations: tuple[str, ...] = ()
    tool_calls: int = 0
    tool_failures: int = 0
    tool_refusals: int = 0
    model: str = "deterministic"
    prompt_version: str = "v1"
    outcome: str = "unknown"
    duration_ms: int = 0
    error: str | None = None

    @property
    def grounded(self) -> bool:
        return bool(self.citations)

    @property
    def used_model(self) -> bool:
        return self.model not in {"deterministic", "", None}

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "agent": self.agent,
            "started_at": self.started_at.isoformat(),
            "summary": self.summary,
            "confidence": round(self.confidence, 4),
            "degraded": self.degraded,
            "disagreements": self.disagreements,
            "citations": list(self.citations),
            "tool_calls": self.tool_calls,
            "tool_failures": self.tool_failures,
            "tool_refusals": self.tool_refusals,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "outcome": self.outcome,
            "duration_ms": self.duration_ms,
            "error": self.error,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "RunEvidence":
        started = row.get("started_at") or row.get("created_at")
        if isinstance(started, str):
            started = datetime.fromisoformat(started.replace("Z", "+00:00"))
        elif started is None:
            started = datetime.now(timezone.utc)
        citations = row.get("citations") or ()
        if isinstance(citations, str):
            citations = tuple(c.strip() for c in citations.split(",") if c.strip())
        return cls(
            run_id=str(row["run_id"]),
            agent=str(row["agent"]),
            started_at=started,
            summary=str(row.get("summary") or ""),
            confidence=float(row.get("confidence") or 0.0),
            degraded=bool(row.get("degraded", False)),
            disagreements=int(row.get("disagreements") or 0),
            citations=tuple(str(c) for c in citations),
            tool_calls=int(row.get("tool_calls") or 0),
            tool_failures=int(row.get("tool_failures") or 0),
            tool_refusals=int(row.get("tool_refusals") or 0),
            model=str(row.get("model") or "deterministic"),
            prompt_version=str(row.get("prompt_version") or "v1"),
            outcome=str(row.get("outcome") or "unknown"),
            duration_ms=int(row.get("duration_ms") or 0),
            error=row.get("error"),
        )


@dataclass(slots=True)
class Finding:
    """One thing worth changing, with the evidence and a proposed fix."""

    kind: str
    severity: str
    agent: str
    title: str
    detail: str
    proposal: str
    evidence: dict[str, Any] = field(default_factory=dict)
    run_ids: tuple[str, ...] = ()
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        if self.severity not in SEVERITY_ORDER:
            raise ValueError(f"unknown severity {self.severity!r}")

    @property
    def fingerprint(self) -> str:
        """Stable id so the same finding is not re-filed every cycle."""
        basis = f"{self.kind}|{self.agent}|{self.title}"
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]

    @property
    def id(self) -> str:
        return f"imp_{self.fingerprint}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "severity": self.severity,
            "agent": self.agent,
            "title": self.title,
            "detail": self.detail,
            "proposal": self.proposal,
            "evidence": dict(self.evidence),
            "run_ids": list(self.run_ids),
            "status": "proposed",
            "created_at": self.created_at.isoformat(),
        }


@dataclass(slots=True)
class ImprovementReport:
    """The analyzer's output for one review pass."""

    window_start: datetime
    window_end: datetime
    runs_analyzed: int
    findings: list[Finding] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    def by_severity(self) -> dict[str, int]:
        counts = Counter(f.severity for f in self.findings)
        return {sev: counts.get(sev, 0) for sev in SEVERITY_ORDER}

    def top(self, limit: int = 5) -> list[Finding]:
        ordered = sorted(
            self.findings,
            key=lambda f: (-SEVERITY_ORDER[f.severity], f.agent, f.kind),
        )
        return ordered[:limit]

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "runs_analyzed": self.runs_analyzed,
            "findings": [f.to_dict() for f in self.findings],
            "by_severity": self.by_severity(),
            "metrics": dict(self.metrics),
        }


# ---------------------------------------------------------------------------
# Detectors
# ---------------------------------------------------------------------------


def _detect_degradation(runs: Sequence[RunEvidence]) -> list[Finding]:
    findings: list[Finding] = []
    by_agent: dict[str, list[RunEvidence]] = defaultdict(list)
    for run in runs:
        by_agent[run.agent].append(run)

    for agent, agent_runs in sorted(by_agent.items()):
        if len(agent_runs) < MIN_RUNS_FOR_RATE:
            continue
        degraded = [r for r in agent_runs if r.degraded]
        rate = len(degraded) / len(agent_runs)
        if rate < 0.25:
            continue
        severity = "critical" if rate >= 0.75 else "high" if rate >= 0.5 else "medium"
        findings.append(
            Finding(
                kind="degradation",
                severity=severity,
                agent=agent,
                title=f"{agent} degraded on {len(degraded)}/{len(agent_runs)} runs",
                detail=(
                    f"{rate:.0%} of {agent} runs fell back to the deterministic template. "
                    "That means validation failed - either a required fact was missing from "
                    "the context pack, or the model's numbers contradicted the engine twice."
                ),
                proposal=(
                    f"Review the {agent} prompt and its required_facts. If the missing facts "
                    "are upstream, fix the context-pack builder; if the model keeps inventing "
                    "numbers, tighten the prompt to forbid arithmetic and cite only pack keys."
                ),
                evidence={"rate": round(rate, 4), "degraded": len(degraded), "total": len(agent_runs)},
                run_ids=tuple(r.run_id for r in degraded[:10]),
            )
        )
    return findings


def _detect_disagreement(runs: Sequence[RunEvidence]) -> list[Finding]:
    findings: list[Finding] = []
    by_agent: dict[str, list[RunEvidence]] = defaultdict(list)
    for run in runs:
        by_agent[run.agent].append(run)

    for agent, agent_runs in sorted(by_agent.items()):
        with_disagreement = [r for r in agent_runs if r.disagreements > 0]
        if not with_disagreement:
            continue
        rate = len(with_disagreement) / len(agent_runs)
        severity = "high" if rate >= 0.3 else "medium"
        findings.append(
            Finding(
                kind="disagreement",
                severity=severity,
                agent=agent,
                title=f"{agent} contradicted the engine on {len(with_disagreement)} runs",
                detail=(
                    f"{len(with_disagreement)} of {len(agent_runs)} runs had at least one "
                    "numeric claim that did not match the context pack. The engine value was "
                    "kept in every case, so no bad number reached a user - but the model is "
                    "still attempting arithmetic it should not be doing."
                ),
                proposal=(
                    f"Add an explicit instruction to the {agent} prompt: never compute, "
                    "estimate or restate a number; quote the pack key verbatim. Consider "
                    "removing any derived metric from the prompt that the model could "
                    "recompute itself."
                ),
                evidence={
                    "rate": round(rate, 4),
                    "runs_with_disagreement": len(with_disagreement),
                    "total_disagreements": sum(r.disagreements for r in agent_runs),
                },
                run_ids=tuple(r.run_id for r in with_disagreement[:10]),
            )
        )
    return findings


def _detect_tool_failure(runs: Sequence[RunEvidence]) -> list[Finding]:
    findings: list[Finding] = []
    by_agent: dict[str, list[RunEvidence]] = defaultdict(list)
    for run in runs:
        by_agent[run.agent].append(run)

    for agent, agent_runs in sorted(by_agent.items()):
        calls = sum(r.tool_calls for r in agent_runs)
        failures = sum(r.tool_failures for r in agent_runs)
        refusals = sum(r.tool_refusals for r in agent_runs)
        if calls == 0:
            continue
        bad = failures + refusals
        rate = bad / calls
        if rate < 0.2:
            continue
        severity = "high" if rate >= 0.5 else "medium"
        findings.append(
            Finding(
                kind="tool_failure",
                severity=severity,
                agent=agent,
                title=f"{agent} had {bad}/{calls} tool calls fail or be refused",
                detail=(
                    f"{failures} failures and {refusals} policy refusals out of {calls} calls. "
                    "Refusals usually mean the agent is reaching for a tool its scopes or the "
                    "active skill set do not permit; failures usually mean a bad argument."
                ),
                proposal=(
                    f"Check the {agent} tool allow-list against the skills it loads. If the "
                    "refusals are legitimate, add the missing scope or skill; if the agent is "
                    "calling the wrong tool, sharpen the tool descriptions so selection is "
                    "unambiguous."
                ),
                evidence={
                    "rate": round(rate, 4),
                    "failures": failures,
                    "refusals": refusals,
                    "calls": calls,
                },
                run_ids=tuple(r.run_id for r in agent_runs if r.tool_failures or r.tool_refusals)[:10],
            )
        )
    return findings


def _detect_low_confidence(runs: Sequence[RunEvidence]) -> list[Finding]:
    findings: list[Finding] = []
    by_agent: dict[str, list[RunEvidence]] = defaultdict(list)
    for run in runs:
        if not run.degraded:
            by_agent[run.agent].append(run)

    for agent, agent_runs in sorted(by_agent.items()):
        if len(agent_runs) < MIN_RUNS_FOR_RATE:
            continue
        confidences = [r.confidence for r in agent_runs]
        mean = statistics.fmean(confidences)
        if mean >= 0.5:
            continue
        findings.append(
            Finding(
                kind="low_confidence",
                severity="medium",
                agent=agent,
                title=f"{agent} mean confidence is {mean:.2f}",
                detail=(
                    f"Across {len(agent_runs)} non-degraded runs the mean confidence is "
                    f"{mean:.2f}. Confidence is derived from data quality, so this points at "
                    "stale or degraded market data rather than at the model."
                ),
                proposal=(
                    "Check the market-data freshness feeding this agent's context pack. If the "
                    "feed is stale, fix the ingestion path; if it is genuinely degraded, the "
                    "agent is behaving correctly and the threshold should be revisited."
                ),
                evidence={"mean_confidence": round(mean, 4), "runs": len(agent_runs)},
                run_ids=tuple(r.run_id for r in agent_runs if r.confidence < 0.5)[:10],
            )
        )
    return findings


def _detect_repetition(runs: Sequence[RunEvidence]) -> list[Finding]:
    findings: list[Finding] = []
    by_agent: dict[str, list[RunEvidence]] = defaultdict(list)
    for run in runs:
        by_agent[run.agent].append(run)

    for agent, agent_runs in sorted(by_agent.items()):
        if len(agent_runs) < 4:
            continue
        ordered = sorted(agent_runs, key=lambda r: r.started_at)
        recent = ordered[-5:]
        summaries = [r.summary.strip().lower() for r in recent if r.summary.strip()]
        if len(summaries) < 4:
            continue
        counts = Counter(summaries)
        top_summary, top_count = counts.most_common(1)[0]
        if top_count < 4:
            continue
        findings.append(
            Finding(
                kind="repetition",
                severity="low",
                agent=agent,
                title=f"{agent} repeated the same conclusion {top_count} times",
                detail=(
                    f"The last {len(recent)} runs produced the same summary {top_count} times. "
                    "Either nothing is changing in the market - in which case the agent should "
                    "say so explicitly - or the agent is not incorporating new information."
                ),
                proposal=(
                    f"Add a novelty check to the {agent} skill: if the conclusion is unchanged "
                    "from the previous run, state what was checked and why the conclusion "
                    "holds, rather than restating it. Also confirm the context pack is actually "
                    "changing between runs."
                ),
                evidence={"repeats": top_count, "window": len(recent)},
                run_ids=tuple(r.run_id for r in recent),
            )
        )
    return findings


def _detect_missing_grounding(runs: Sequence[RunEvidence]) -> list[Finding]:
    findings: list[Finding] = []
    by_agent: dict[str, list[RunEvidence]] = defaultdict(list)
    for run in runs:
        if run.used_model:
            by_agent[run.agent].append(run)

    for agent, agent_runs in sorted(by_agent.items()):
        if len(agent_runs) < MIN_RUNS_FOR_RATE:
            continue
        ungrounded = [r for r in agent_runs if not r.grounded]
        rate = len(ungrounded) / len(agent_runs)
        if rate < 0.5:
            continue
        findings.append(
            Finding(
                kind="missing_grounding",
                severity="medium",
                agent=agent,
                title=f"{agent} answered without knowledge-base citations on {len(ungrounded)} runs",
                detail=(
                    f"{rate:.0%} of model-backed {agent} runs cited no knowledge-base passage. "
                    "The agent is answering from parametric memory, which cannot be audited and "
                    "may be out of date."
                ),
                proposal=(
                    f"Require at least one citation in the {agent} prompt, and make the runtime "
                    "retrieve before it calls the model. If the corpus has no relevant document, "
                    "add one - an ungrounded answer is worse than an explicit 'no reference found'."
                ),
                evidence={"rate": round(rate, 4), "ungrounded": len(ungrounded), "total": len(agent_runs)},
                run_ids=tuple(r.run_id for r in ungrounded[:10]),
            )
        )
    return findings


#: The detector table. Adding a detector is a one-line change here.
DETECTORS: tuple[tuple[str, Any], ...] = (
    ("degradation", _detect_degradation),
    ("disagreement", _detect_disagreement),
    ("tool_failure", _detect_tool_failure),
    ("low_confidence", _detect_low_confidence),
    ("repetition", _detect_repetition),
    ("missing_grounding", _detect_missing_grounding),
)


# ---------------------------------------------------------------------------
# The analyzer
# ---------------------------------------------------------------------------


class SelfImprovementAnalyzer:
    """Reviews a window of runs and produces findings plus proposals.

    The analyzer is stateless: give it runs, get findings. Persistence is the
    caller's job (the API layer writes them to ``agent_improvements``), which
    keeps this class trivially testable and lets the same logic run in a cron
    job, a CLI, or a test.
    """

    def __init__(
        self,
        *,
        detectors: Sequence[tuple[str, Any]] | None = None,
        min_runs: int = 1,
    ) -> None:
        self.detectors = tuple(detectors or DETECTORS)
        self.min_runs = min_runs

    def analyze(
        self,
        runs: Iterable[RunEvidence | Mapping[str, Any]],
        *,
        window_start: datetime | None = None,
        window_end: datetime | None = None,
    ) -> ImprovementReport:
        evidence = [
            run if isinstance(run, RunEvidence) else RunEvidence.from_row(run) for run in runs
        ]
        evidence.sort(key=lambda r: r.started_at)

        now = datetime.now(timezone.utc)
        start = window_start or (evidence[0].started_at if evidence else now)
        end = window_end or (evidence[-1].started_at if evidence else now)

        findings: list[Finding] = []
        if len(evidence) >= self.min_runs:
            for _name, detector in self.detectors:
                try:
                    findings.extend(detector(evidence))
                except Exception:  # noqa: BLE001 - one bad detector must not stop the review
                    import logging

                    logging.getLogger(__name__).warning(
                        "detector %s failed", _name, exc_info=True
                    )

        # De-duplicate by fingerprint, keeping the highest severity.
        best: dict[str, Finding] = {}
        for finding in findings:
            existing = best.get(finding.fingerprint)
            if existing is None or SEVERITY_ORDER[finding.severity] > SEVERITY_ORDER[existing.severity]:
                best[finding.fingerprint] = finding
        unique = sorted(
            best.values(), key=lambda f: (-SEVERITY_ORDER[f.severity], f.agent, f.kind)
        )

        return ImprovementReport(
            window_start=start,
            window_end=end,
            runs_analyzed=len(evidence),
            findings=unique,
            metrics=self._metrics(evidence),
        )

    def _metrics(self, runs: Sequence[RunEvidence]) -> dict[str, Any]:
        if not runs:
            return {"runs": 0}
        total = len(runs)
        return {
            "runs": total,
            "agents": sorted({r.agent for r in runs}),
            "degraded_rate": round(sum(1 for r in runs if r.degraded) / total, 4),
            "disagreement_rate": round(sum(1 for r in runs if r.disagreements) / total, 4),
            "grounded_rate": round(sum(1 for r in runs if r.grounded) / total, 4),
            "model_backed_rate": round(sum(1 for r in runs if r.used_model) / total, 4),
            "mean_confidence": round(statistics.fmean([r.confidence for r in runs]), 4),
            "tool_calls": sum(r.tool_calls for r in runs),
            "tool_failures": sum(r.tool_failures for r in runs),
            "mean_duration_ms": int(statistics.fmean([r.duration_ms for r in runs])),
        }
