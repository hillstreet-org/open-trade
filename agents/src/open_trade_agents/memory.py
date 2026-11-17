"""Persistent memory: what an agent carries from one run to the next.

Without this, every cycle starts amnesiac - it re-derives the same conclusions,
repeats the same mistakes, and cannot notice that a regime changed three runs
ago. With it, an agent can say "last time I flagged this, and here is what
happened".

Three tiers, because they have genuinely different lifetimes and different
retrieval rules:

``working``
    Scratch state for the current run only. Never persisted. Holds the context
    pack digest, intermediate reasoning notes, and the tool results already
    consumed. Cleared when the run ends.

``episodic``
    One record per run: what the agent saw, what it concluded, how confident it
    was, whether it degraded, and what the outcome was once known. This is the
    raw material the self-improvement loop analyses.

``semantic``
    Durable, de-duplicated statements the agent has learned - "the 15m momentum
    filter underperforms in low-volatility regimes". Written deliberately, with
    a confidence and a support count, and reinforced or contradicted over time
    rather than appended forever.

Retrieval is scored, not just recency-ordered: recency decays, importance is
declared at write time, and lexical relevance to the current query is measured
with the same tokenizer the knowledge base uses. That combination is what makes
recall useful rather than noisy.

Nothing here stores a number that the engine owns. An episodic record may
*reference* engine facts by key and value for audit, but the memory layer never
becomes a second source of truth for prices or P&L - the engine is re-read.
"""

from __future__ import annotations

import hashlib
import math
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from .knowledge import tokenize

__all__ = [
    "MemoryKind",
    "MemoryRecord",
    "WorkingMemory",
    "EpisodicMemory",
    "SemanticMemory",
    "MemoryStore",
    "InMemoryMemoryStore",
    "recency_weight",
    "score_record",
]

#: Half-life of episodic recency, in hours. A run from two days ago is worth
#: about a quarter of a run from today, which is roughly how fast a trading
#: regime's relevance decays.
EPISODIC_HALF_LIFE_HOURS = 48.0

#: Semantic memories decay far more slowly - a structural lesson should outlive
#: a week of noise.
SEMANTIC_HALF_LIFE_HOURS = 24.0 * 30


class MemoryKind:
    WORKING = "working"
    EPISODIC = "episodic"
    SEMANTIC = "semantic"

    ALL = (WORKING, EPISODIC, SEMANTIC)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def recency_weight(created_at: datetime, *, now: datetime | None = None, half_life_hours: float) -> float:
    """Exponential decay in ``[0, 1]``; 1.0 at creation, 0.5 one half-life later."""
    now = now or _utcnow()
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    age_hours = max(0.0, (now - created_at).total_seconds() / 3600.0)
    return math.pow(0.5, age_hours / max(half_life_hours, 1e-6))


def score_record(
    record: "MemoryRecord",
    query_tokens: Sequence[str],
    *,
    now: datetime | None = None,
    half_life_hours: float = EPISODIC_HALF_LIFE_HOURS,
) -> float:
    """Combined recall score: relevance x importance x recency.

    Multiplicative rather than additive on purpose - a memory that is irrelevant
    to the query should not be rescued by being recent, and a highly relevant
    memory that is ancient should still surface but rank below a fresh one.
    """
    relevance = 0.0
    if query_tokens:
        haystack = set(tokenize(record.text))
        hits = sum(1 for t in query_tokens if t in haystack)
        relevance = hits / len(query_tokens)
    else:
        relevance = 1.0

    importance = max(0.0, min(1.0, float(record.importance)))
    recency = recency_weight(record.created_at, now=now, half_life_hours=half_life_hours)

    # Relevance dominates, but a zero-relevance record still scores 0.
    return relevance * (0.35 + 0.65 * importance) * (0.25 + 0.75 * recency)


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class MemoryRecord:
    """One memory. ``text`` is what gets retrieved; ``payload`` is structured."""

    id: str
    agent: str
    kind: str
    text: str
    payload: dict[str, Any] = field(default_factory=dict)
    importance: float = 0.5
    confidence: float = 0.5
    support: int = 1
    run_id: str | None = None
    user_id: str | None = None
    tags: tuple[str, ...] = ()
    created_at: datetime = field(default_factory=_utcnow)
    last_used_at: datetime | None = None
    use_count: int = 0

    def __post_init__(self) -> None:
        if self.kind not in MemoryKind.ALL:
            raise ValueError(f"unknown memory kind {self.kind!r}")
        self.importance = max(0.0, min(1.0, float(self.importance)))
        self.confidence = max(0.0, min(1.0, float(self.confidence)))

    @property
    def fingerprint(self) -> str:
        """Stable identity for de-duplication of semantic memories."""
        basis = f"{self.agent}|{self.kind}|{self.text.strip().lower()}"
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]

    def touch(self, *, now: datetime | None = None) -> None:
        self.last_used_at = now or _utcnow()
        self.use_count += 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "agent": self.agent,
            "kind": self.kind,
            "text": self.text,
            "payload": dict(self.payload),
            "importance": round(self.importance, 4),
            "confidence": round(self.confidence, 4),
            "support": self.support,
            "run_id": self.run_id,
            "tags": list(self.tags),
            "created_at": self.created_at.isoformat(),
            "last_used_at": self.last_used_at.isoformat() if self.last_used_at else None,
            "use_count": self.use_count,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "MemoryRecord":
        created = row.get("created_at")
        if isinstance(created, str):
            created = datetime.fromisoformat(created.replace("Z", "+00:00"))
        elif created is None:
            created = _utcnow()
        tags = row.get("tags") or ()
        if isinstance(tags, str):
            tags = tuple(t.strip() for t in tags.split(",") if t.strip())
        return cls(
            id=str(row["id"]),
            agent=str(row["agent"]),
            kind=str(row.get("kind") or MemoryKind.EPISODIC),
            text=str(row["text"]),
            payload=dict(row.get("payload") or {}),
            importance=float(row.get("importance") or 0.5),
            confidence=float(row.get("confidence") or 0.5),
            support=int(row.get("support") or 1),
            run_id=row.get("run_id"),
            user_id=row.get("user_id"),
            tags=tuple(str(t) for t in tags),
            created_at=created,
        )


# ---------------------------------------------------------------------------
# Working memory
# ---------------------------------------------------------------------------


class WorkingMemory:
    """Per-run scratch space. Deliberately not persisted.

    It exists so the runtime can pass state between steps of one run without
    threading a dozen arguments through every call, and so a run's intermediate
    state is garbage-collected with the run.
    """

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self._data: dict[str, Any] = {}
        self._notes: list[str] = []
        self._started = time.monotonic()

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def note(self, text: str) -> None:
        if text and text.strip():
            self._notes.append(text.strip())

    @property
    def notes(self) -> list[str]:
        return list(self._notes)

    @property
    def elapsed_ms(self) -> int:
        return int((time.monotonic() - self._started) * 1000)

    def snapshot(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "keys": sorted(self._data),
            "notes": list(self._notes),
            "elapsed_ms": self.elapsed_ms,
        }


# ---------------------------------------------------------------------------
# Stores
# ---------------------------------------------------------------------------


class MemoryStore:
    """Persistence interface. The SQL implementation lives in the API layer."""

    def append(self, record: MemoryRecord) -> MemoryRecord:  # pragma: no cover - interface
        raise NotImplementedError

    def list(
        self,
        *,
        agent: str | None = None,
        kind: str | None = None,
        limit: int = 200,
    ) -> list[MemoryRecord]:  # pragma: no cover - interface
        raise NotImplementedError

    def reinforce(self, record_id: str, *, delta: float = 0.05) -> None:  # pragma: no cover
        raise NotImplementedError


class InMemoryMemoryStore(MemoryStore):
    """A store that lives for the process. Used by tests and by dry runs."""

    def __init__(self) -> None:
        self._records: list[MemoryRecord] = []

    def append(self, record: MemoryRecord) -> MemoryRecord:
        self._records.append(record)
        return record

    def list(
        self,
        *,
        agent: str | None = None,
        kind: str | None = None,
        limit: int = 200,
    ) -> list[MemoryRecord]:
        rows = [
            r
            for r in self._records
            if (agent is None or r.agent == agent) and (kind is None or r.kind == kind)
        ]
        rows.sort(key=lambda r: r.created_at, reverse=True)
        return rows[:limit]

    def reinforce(self, record_id: str, *, delta: float = 0.05) -> None:
        for record in self._records:
            if record.id == record_id:
                record.support += 1
                record.confidence = min(1.0, record.confidence + delta)
                record.touch()
                return

    def __len__(self) -> int:
        return len(self._records)


# ---------------------------------------------------------------------------
# Episodic memory
# ---------------------------------------------------------------------------


class EpisodicMemory:
    """Writes and recalls one record per agent run."""

    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def record_run(
        self,
        *,
        agent: str,
        run_id: str,
        summary: str,
        outcome: str = "unknown",
        confidence: float = 0.5,
        degraded: bool = False,
        facts: Mapping[str, Any] | None = None,
        citations: Sequence[str] = (),
        tags: Sequence[str] = (),
        user_id: str | None = None,
        importance: float | None = None,
    ) -> MemoryRecord:
        """Persist what happened in one run.

        ``importance`` defaults from the outcome: a degraded run or a run that
        lost money is more worth remembering than a quiet one, because those are
        the runs the improvement loop should look at first.
        """
        if importance is None:
            importance = 0.4
            if degraded:
                importance = 0.8
            if outcome in {"loss", "error", "violation"}:
                importance = 0.9
            elif outcome in {"win", "success"}:
                importance = 0.6

        text = summary.strip() or f"{agent} run {run_id} produced no summary"
        record = MemoryRecord(
            id=f"epi_{run_id}_{agent}",
            agent=agent,
            kind=MemoryKind.EPISODIC,
            text=text,
            payload={
                "outcome": outcome,
                "degraded": degraded,
                "facts": dict(facts or {}),
                "citations": list(citations),
            },
            importance=importance,
            confidence=confidence,
            run_id=run_id,
            user_id=user_id,
            tags=tuple(tags),
        )
        return self.store.append(record)

    def recall(
        self,
        query: str,
        *,
        agent: str | None = None,
        limit: int = 5,
        now: datetime | None = None,
    ) -> list[MemoryRecord]:
        rows = self.store.list(agent=agent, kind=MemoryKind.EPISODIC, limit=500)
        tokens = tokenize(query)
        scored = [
            (score_record(r, tokens, now=now, half_life_hours=EPISODIC_HALF_LIFE_HOURS), r)
            for r in rows
        ]
        scored = [pair for pair in scored if pair[0] > 0]
        scored.sort(key=lambda pair: (-pair[0], pair[1].created_at), reverse=False)
        return [r for _score, r in scored[:limit]]


# ---------------------------------------------------------------------------
# Semantic memory
# ---------------------------------------------------------------------------


class SemanticMemory:
    """Durable lessons, de-duplicated and reinforced rather than duplicated."""

    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def learn(
        self,
        *,
        agent: str,
        statement: str,
        confidence: float = 0.5,
        importance: float = 0.6,
        tags: Sequence[str] = (),
        user_id: str | None = None,
        run_id: str | None = None,
    ) -> MemoryRecord:
        """Write a lesson, or reinforce an existing identical one.

        De-duplication is by :attr:`MemoryRecord.fingerprint`, so the same
        lesson observed five times becomes one memory with ``support = 5`` and
        rising confidence - not five near-identical rows that crowd out
        everything else at recall time.
        """
        candidate = MemoryRecord(
            id="",
            agent=agent,
            kind=MemoryKind.SEMANTIC,
            text=statement,
            importance=importance,
            confidence=confidence,
            tags=tuple(tags),
            user_id=user_id,
            run_id=run_id,
        )
        fingerprint = candidate.fingerprint

        for existing in self.store.list(agent=agent, kind=MemoryKind.SEMANTIC, limit=1000):
            if existing.fingerprint == fingerprint:
                # ``reinforce`` already bumps ``support`` and confidence; doing it
                # again here would count every observation twice.
                self.store.reinforce(existing.id, delta=0.05)
                return existing

        candidate.id = f"sem_{fingerprint}"
        return self.store.append(candidate)

    def recall(
        self,
        query: str,
        *,
        agent: str | None = None,
        limit: int = 5,
        now: datetime | None = None,
    ) -> list[MemoryRecord]:
        rows = self.store.list(agent=agent, kind=MemoryKind.SEMANTIC, limit=1000)
        tokens = tokenize(query)
        scored = [
            (score_record(r, tokens, now=now, half_life_hours=SEMANTIC_HALF_LIFE_HOURS), r)
            for r in rows
        ]
        scored = [pair for pair in scored if pair[0] > 0]
        scored.sort(key=lambda pair: -pair[0])
        return [r for _score, r in scored[:limit]]


# ---------------------------------------------------------------------------
# Facade
# ---------------------------------------------------------------------------


class Memory:
    """The three tiers behind one object, which is what the runtime holds."""

    def __init__(self, store: MemoryStore | None = None) -> None:
        # ``store or InMemoryMemoryStore()`` would be a bug: an *empty* store is
        # falsy (it defines ``__len__``), so the caller's store would be silently
        # replaced by a fresh one and nothing would ever persist across runs.
        self.store: MemoryStore = store if store is not None else InMemoryMemoryStore()
        self.episodic = EpisodicMemory(self.store)
        self.semantic = SemanticMemory(self.store)
        self.working: WorkingMemory | None = None

    def begin_run(self, run_id: str) -> WorkingMemory:
        self.working = WorkingMemory(run_id)
        return self.working

    def end_run(self) -> None:
        self.working = None

    def recall_block(
        self,
        query: str,
        *,
        agent: str | None = None,
        limit: int = 4,
        max_chars: int = 2000,
    ) -> tuple[str, list[str]]:
        """Render recalled memories as a prompt block plus their ids.

        Episodic and semantic memories are interleaved by score so the model
        sees the most useful context first, regardless of which tier it came
        from.
        """
        episodes = self.episodic.recall(query, agent=agent, limit=limit)
        lessons = self.semantic.recall(query, agent=agent, limit=limit)
        tokens = tokenize(query)

        combined: list[tuple[float, str, MemoryRecord]] = []
        for record in episodes:
            combined.append(
                (
                    score_record(record, tokens, half_life_hours=EPISODIC_HALF_LIFE_HOURS),
                    "episodic",
                    record,
                )
            )
        for record in lessons:
            combined.append(
                (
                    score_record(record, tokens, half_life_hours=SEMANTIC_HALF_LIFE_HOURS),
                    "semantic",
                    record,
                )
            )
        combined.sort(key=lambda item: -item[0])

        lines: list[str] = []
        ids: list[str] = []
        used = 0
        for _score, tier, record in combined[: limit * 2]:
            entry = f"[{tier}:{record.id}] {record.text.strip()}"
            if used + len(entry) > max_chars:
                break
            lines.append(entry)
            ids.append(record.id)
            used += len(entry)
        return "\n".join(lines), ids
