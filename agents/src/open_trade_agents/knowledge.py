"""Knowledge base: what the agents are allowed to *know*.

An agent that cannot retrieve is an agent that improvises. This module gives the
runtime a small, auditable corpus it can search before it reasons, so answers are
grounded in documents the operator actually put there rather than in whatever the
model happened to absorb during training.

Design choices, and why
-----------------------
**Deterministic retrieval, not embeddings, by default.** The default scorer is
BM25 over a normalised token stream. It needs no network, no model, no vector
database, and it returns the *same* ranking for the same query every time - which
matters when a trading decision has to be explainable after the fact. An
embedding backend can be plugged in through :class:`EmbeddingScorer` when a
deployment wants semantic recall, but it is opt-in, never required.

**Chunking is structural.** Documents are split on paragraph boundaries with a
token budget and an overlap, so a retrieved chunk is a coherent passage rather
than a sentence cut in half. Every chunk keeps its document id, ordinal and
character offsets, which is what makes a citation verifiable.

**Citations are mandatory.** :meth:`KnowledgeBase.search` returns
:class:`RetrievedChunk` objects carrying ``citation`` strings of the form
``kb:<doc_slug>#<ordinal>``. The runtime puts those in the prompt and copies them
into the result, so a reader can trace any claim back to a passage.

**No numbers are invented here.** The knowledge base stores prose and reference
material. Live prices, fills and P&L come from the engine through the
``ContextPack``; a document that mentions a price is a *document*, not a fact.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Protocol, Sequence

__all__ = [
    "Document",
    "Chunk",
    "RetrievedChunk",
    "KnowledgeBase",
    "Scorer",
    "BM25Scorer",
    "EmbeddingScorer",
    "tokenize",
    "chunk_text",
    "DEFAULT_CHUNK_TOKENS",
    "DEFAULT_OVERLAP_TOKENS",
]

DEFAULT_CHUNK_TOKENS = 180
DEFAULT_OVERLAP_TOKENS = 40

_WORD_RE = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")
_STOPWORDS = frozenset(
    """
    a an and are as at be been but by can could did do does for from had has have
    how i if in into is it its may might must no not of on or our should so than
    that the their them then there these they this to was we were what when where
    which who why will with would you your
    """.split()
)


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens with stopwords removed.

    Kept deliberately simple and dependency-free: the same text always produces
    the same tokens, on any machine, in any Python version.
    """
    return [t for t in _WORD_RE.findall(text.lower()) if t not in _STOPWORDS]


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Document:
    """A source document in the knowledge base."""

    slug: str
    title: str
    body: str
    kind: str = "note"
    tags: tuple[str, ...] = ()
    source_uri: str | None = None
    version: int = 1
    enabled: bool = True

    def __post_init__(self) -> None:
        if not self.slug:
            raise ValueError("document slug must not be empty")
        if not self.body.strip():
            raise ValueError(f"document {self.slug!r} has an empty body")

    @property
    def content_hash(self) -> str:
        """Stable hash of the body, used to skip re-indexing unchanged docs."""
        return hashlib.sha256(self.body.encode("utf-8")).hexdigest()[:16]

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "Document":
        tags = row.get("tags") or ()
        if isinstance(tags, str):
            tags = tuple(t.strip() for t in tags.split(",") if t.strip())
        return cls(
            slug=str(row["slug"]),
            title=str(row.get("title") or row["slug"]),
            body=str(row["body"]),
            kind=str(row.get("kind") or "note"),
            tags=tuple(str(t) for t in tags),
            source_uri=row.get("source_uri"),
            version=int(row.get("version") or 1),
            enabled=bool(row.get("enabled", True)),
        )


@dataclass(frozen=True, slots=True)
class Chunk:
    """A retrievable passage of a document."""

    doc_slug: str
    ordinal: int
    text: str
    start: int
    end: int
    tokens: tuple[str, ...] = ()

    @property
    def citation(self) -> str:
        return f"kb:{self.doc_slug}#{self.ordinal}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_slug": self.doc_slug,
            "ordinal": self.ordinal,
            "text": self.text,
            "start": self.start,
            "end": self.end,
            "citation": self.citation,
        }


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    """A chunk plus its score and the document metadata needed to cite it."""

    chunk: Chunk
    score: float
    title: str
    kind: str
    tags: tuple[str, ...] = ()

    @property
    def citation(self) -> str:
        return self.chunk.citation

    def to_dict(self) -> dict[str, Any]:
        return {
            "citation": self.citation,
            "doc_slug": self.chunk.doc_slug,
            "title": self.title,
            "kind": self.kind,
            "tags": list(self.tags),
            "score": round(self.score, 6),
            "text": self.chunk.text,
        }


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------


def chunk_text(
    text: str,
    *,
    max_tokens: int = DEFAULT_CHUNK_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[tuple[str, int, int]]:
    """Split ``text`` into ``(chunk, start, end)`` triples on paragraph bounds.

    The splitter walks paragraphs and packs them until the token budget is
    reached, then starts a new chunk that repeats the tail of the previous one
    (``overlap_tokens``) so a fact spanning a boundary is still retrievable.
    A single paragraph longer than the budget is split on sentence boundaries,
    and only as a last resort on whitespace - never mid-word.
    """
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    overlap_tokens = max(0, min(overlap_tokens, max_tokens // 2))

    paragraphs: list[tuple[str, int]] = []
    cursor = 0
    for raw in re.split(r"(\n\s*\n)", text):
        if not raw:
            continue
        if re.fullmatch(r"\n\s*\n", raw):
            cursor += len(raw)
            continue
        paragraphs.append((raw, cursor))
        cursor += len(raw)

    if not paragraphs:
        return []

    chunks: list[tuple[str, int, int]] = []
    buf: list[tuple[str, int]] = []
    buf_tokens = 0

    def flush() -> None:
        nonlocal buf, buf_tokens
        if not buf:
            return
        start = buf[0][1]
        end = buf[-1][1] + len(buf[-1][0])
        body = text[start:end]
        if body.strip():
            chunks.append((body.strip(), start, end))
        # Carry the tail forward for overlap.
        if overlap_tokens and len(buf) > 1:
            tail: list[tuple[str, int]] = []
            tail_tokens = 0
            for para, offset in reversed(buf):
                tail.insert(0, (para, offset))
                tail_tokens += len(tokenize(para))
                if tail_tokens >= overlap_tokens:
                    break
            buf = tail
            buf_tokens = tail_tokens
        else:
            buf = []
            buf_tokens = 0

    for para, offset in paragraphs:
        para_tokens = len(tokenize(para))
        if para_tokens > max_tokens:
            flush()
            for piece, p_start, p_end in _split_long_paragraph(
                para, offset, max_tokens=max_tokens
            ):
                chunks.append((piece, p_start, p_end))
            buf, buf_tokens = [], 0
            continue
        if buf_tokens + para_tokens > max_tokens and buf:
            flush()
        buf.append((para, offset))
        buf_tokens += para_tokens

    # Final flush without overlap carry-over.
    if buf:
        start = buf[0][1]
        end = buf[-1][1] + len(buf[-1][0])
        body = text[start:end]
        if body.strip():
            chunks.append((body.strip(), start, end))

    # De-duplicate identical spans produced by the overlap carry.
    seen: set[tuple[int, int]] = set()
    unique: list[tuple[str, int, int]] = []
    for body, start, end in chunks:
        if (start, end) in seen:
            continue
        seen.add((start, end))
        unique.append((body, start, end))
    return unique


def _split_long_paragraph(
    para: str, offset: int, *, max_tokens: int
) -> list[tuple[str, int, int]]:
    """Split an over-long paragraph on sentence, then word, boundaries."""
    sentences = re.split(r"(?<=[.!?])\s+", para)
    out: list[tuple[str, int, int]] = []
    buf: list[str] = []
    buf_tokens = 0
    cursor = offset

    def emit() -> None:
        nonlocal buf, buf_tokens, cursor
        if not buf:
            return
        body = " ".join(buf).strip()
        if body:
            out.append((body, cursor, cursor + len(body)))
            cursor += len(body) + 1
        buf, buf_tokens = [], 0

    for sentence in sentences:
        s_tokens = len(tokenize(sentence))
        if s_tokens > max_tokens:
            emit()
            words = sentence.split()
            piece: list[str] = []
            piece_tokens = 0
            for word in words:
                w_tokens = len(tokenize(word)) or 1
                if piece_tokens + w_tokens > max_tokens and piece:
                    body = " ".join(piece)
                    out.append((body, cursor, cursor + len(body)))
                    cursor += len(body) + 1
                    piece, piece_tokens = [], 0
                piece.append(word)
                piece_tokens += w_tokens
            if piece:
                body = " ".join(piece)
                out.append((body, cursor, cursor + len(body)))
                cursor += len(body) + 1
            continue
        if buf_tokens + s_tokens > max_tokens and buf:
            emit()
        buf.append(sentence)
        buf_tokens += s_tokens
    emit()
    return out


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


class Scorer(Protocol):
    """Ranks chunks against a query. Higher is better."""

    def score(self, query_tokens: Sequence[str], chunk: Chunk, corpus: "Corpus") -> float: ...


@dataclass(slots=True)
class Corpus:
    """Index statistics a scorer needs. Rebuilt whenever documents change."""

    chunks: list[Chunk] = field(default_factory=list)
    doc_freq: Counter = field(default_factory=Counter)
    avg_len: float = 0.0

    def rebuild(self, chunks: Iterable[Chunk]) -> None:
        self.chunks = list(chunks)
        self.doc_freq = Counter()
        total = 0
        for chunk in self.chunks:
            total += len(chunk.tokens)
            for token in set(chunk.tokens):
                self.doc_freq[token] += 1
        self.avg_len = (total / len(self.chunks)) if self.chunks else 0.0

    @property
    def n(self) -> int:
        return len(self.chunks)


class BM25Scorer:
    """Okapi BM25. Deterministic, no training, no network.

    ``k1`` controls term-frequency saturation and ``b`` the length
    normalisation; the defaults are the standard values and are not tuned here,
    because a tuned scorer would be harder to explain to an auditor.
    """

    def __init__(self, *, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b

    def score(self, query_tokens: Sequence[str], chunk: Chunk, corpus: Corpus) -> float:
        if not query_tokens or not chunk.tokens:
            return 0.0
        counts = Counter(chunk.tokens)
        length = len(chunk.tokens)
        avg = corpus.avg_len or 1.0
        total = 0.0
        for term in query_tokens:
            tf = counts.get(term, 0)
            if not tf:
                continue
            df = corpus.doc_freq.get(term, 0)
            idf = math.log(1 + (corpus.n - df + 0.5) / (df + 0.5))
            denom = tf + self.k1 * (1 - self.b + self.b * length / avg)
            total += idf * (tf * (self.k1 + 1)) / (denom or 1.0)
        return total


class EmbeddingScorer:
    """Optional semantic scorer over a caller-supplied embedding function.

    The function must map a list of strings to a list of equal-length float
    vectors. Cosine similarity is used. This is opt-in because it introduces a
    network dependency and non-determinism; the default path stays lexical.
    """

    def __init__(self, embed: Any, *, cache: dict[str, list[float]] | None = None) -> None:
        self._embed = embed
        self._cache = cache if cache is not None else {}

    def _vector(self, text: str) -> list[float]:
        key = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if key not in self._cache:
            vectors = self._embed([text])
            self._cache[key] = list(vectors[0])
        return self._cache[key]

    def score(self, query_tokens: Sequence[str], chunk: Chunk, corpus: Corpus) -> float:  # noqa: ARG002
        query = " ".join(query_tokens)
        if not query:
            return 0.0
        a = self._vector(query)
        b = self._vector(chunk.text)
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a)) or 1.0
        nb = math.sqrt(sum(y * y for y in b)) or 1.0
        return dot / (na * nb)


# ---------------------------------------------------------------------------
# The knowledge base
# ---------------------------------------------------------------------------


class KnowledgeBase:
    """An in-memory, deterministic index over a set of documents.

    The runtime loads documents from ``open_trade.knowledge_documents`` at the
    start of a run and calls :meth:`search` before each model call. Nothing is
    cached across processes, so a document edit takes effect on the next run.
    """

    def __init__(
        self,
        documents: Iterable[Document | Mapping[str, Any]] = (),
        *,
        scorer: Scorer | None = None,
        max_tokens: int = DEFAULT_CHUNK_TOKENS,
        overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
    ) -> None:
        self._docs: dict[str, Document] = {}
        self._chunks: dict[str, list[Chunk]] = {}
        self._corpus = Corpus()
        self.scorer: Scorer = scorer or BM25Scorer()
        self.max_tokens = max_tokens
        self.overlap_tokens = overlap_tokens
        for doc in documents:
            self.add(doc)

    # -- construction ------------------------------------------------------

    def add(self, document: Document | Mapping[str, Any]) -> Document:
        doc = document if isinstance(document, Document) else Document.from_row(document)
        self._docs[doc.slug] = doc
        self._chunks[doc.slug] = [
            Chunk(
                doc_slug=doc.slug,
                ordinal=i,
                text=body,
                start=start,
                end=end,
                tokens=tuple(tokenize(body)),
            )
            for i, (body, start, end) in enumerate(
                chunk_text(doc.body, max_tokens=self.max_tokens, overlap_tokens=self.overlap_tokens)
            )
        ]
        self._reindex()
        return doc

    def extend(self, documents: Iterable[Document | Mapping[str, Any]]) -> None:
        for doc in documents:
            self.add(doc)

    def _reindex(self) -> None:
        all_chunks: list[Chunk] = []
        for slug in sorted(self._chunks):
            doc = self._docs[slug]
            if not doc.enabled:
                continue
            all_chunks.extend(self._chunks[slug])
        self._corpus.rebuild(all_chunks)

    # -- inspection --------------------------------------------------------

    def __len__(self) -> int:
        return len(self._docs)

    @property
    def chunk_count(self) -> int:
        return self._corpus.n

    def documents(self) -> list[Document]:
        return [self._docs[s] for s in sorted(self._docs)]

    def get(self, slug: str) -> Document | None:
        return self._docs.get(slug)

    def stats(self) -> dict[str, Any]:
        return {
            "documents": len(self._docs),
            "chunks": self._corpus.n,
            "avg_chunk_tokens": round(self._corpus.avg_len, 2),
            "scorer": type(self.scorer).__name__,
        }

    # -- retrieval ---------------------------------------------------------

    def search(
        self,
        query: str,
        *,
        limit: int = 5,
        min_score: float = 0.0,
        kinds: Sequence[str] | None = None,
        tags: Sequence[str] | None = None,
    ) -> list[RetrievedChunk]:
        """Return the best chunks for ``query``, best first.

        Ties are broken by ``(doc_slug, ordinal)`` so the ordering is total and
        reproducible - two runs with the same corpus and query return the same
        list in the same order.
        """
        query_tokens = tokenize(query)
        if not query_tokens or not self._corpus.chunks:
            return []

        kind_filter = set(kinds) if kinds else None
        tag_filter = set(tags) if tags else None

        scored: list[tuple[float, str, int, Chunk]] = []
        for chunk in self._corpus.chunks:
            doc = self._docs[chunk.doc_slug]
            if kind_filter and doc.kind not in kind_filter:
                continue
            if tag_filter and not (tag_filter & set(doc.tags)):
                continue
            score = self.scorer.score(query_tokens, chunk, self._corpus)
            if score <= min_score:
                continue
            scored.append((score, chunk.doc_slug, chunk.ordinal, chunk))

        scored.sort(key=lambda item: (-item[0], item[1], item[2]))
        results: list[RetrievedChunk] = []
        for score, _slug, _ordinal, chunk in scored[: max(0, limit)]:
            doc = self._docs[chunk.doc_slug]
            results.append(
                RetrievedChunk(
                    chunk=chunk, score=score, title=doc.title, kind=doc.kind, tags=doc.tags
                )
            )
        return results

    def context_block(
        self, query: str, *, limit: int = 5, max_chars: int = 4000
    ) -> tuple[str, list[str]]:
        """Render retrieved chunks as a prompt block plus the citation list.

        The block is what goes into the system prompt; the citations are what
        the runtime copies into the result so a reader can verify the grounding.
        """
        hits = self.search(query, limit=limit)
        if not hits:
            return "", []
        lines: list[str] = []
        citations: list[str] = []
        used = 0
        for hit in hits:
            entry = f"[{hit.citation}] {hit.title}\n{hit.chunk.text.strip()}"
            if used + len(entry) > max_chars:
                break
            lines.append(entry)
            citations.append(hit.citation)
            used += len(entry)
        return "\n\n".join(lines), citations
