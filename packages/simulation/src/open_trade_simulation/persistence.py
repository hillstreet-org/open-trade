"""Restart-safe persistence.

Two layers, both crash-safe:

1. ``JsonSnapshotStore`` - periodic full state snapshot, written atomically
   (temp file + ``os.replace``) so a crash mid-write never leaves a truncated
   snapshot.
2. ``JournalStore`` - append-only JSONL of every state-changing event, fsynced
   per line. On restart the snapshot is loaded and the journal replayed from the
   snapshot's sequence number, so no fill is ever lost.

This is deliberately file-based rather than database-based: the simulation
engine must be usable in a backtest process with no database, and the API layer
persists the same state to Postgres for querying.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class JsonSnapshotStore:
    """Atomic JSON snapshot writer/reader."""

    path: Path

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, payload: dict[str, Any]) -> None:
        payload = {**payload, "snapshot_at": utcnow().isoformat()}
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".snapshot-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def read(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except (json.JSONDecodeError, OSError):
            # A corrupt snapshot is recoverable: fall back to journal replay.
            return None


@dataclass(slots=True)
class JournalStore:
    """Append-only JSONL event journal, fsynced per record."""

    path: Path

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, event: dict[str, Any]) -> None:
        record = {**event, "recorded_at": utcnow().isoformat()}
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def replay(self, *, after_seq: int = 0) -> Iterator[dict[str, Any]]:
        if not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    # A torn final line from a crash: skip it, the snapshot
                    # covers everything up to the last successful fsync.
                    continue
                if int(record.get("seq", 0)) > after_seq:
                    yield record

    def truncate(self) -> None:
        if self.path.exists():
            self.path.unlink()


@dataclass(slots=True)
class RestartSafeStore:
    """Snapshot + journal pair with a single load/save contract."""

    directory: Path
    name: str = "portfolio"
    snapshot: JsonSnapshotStore = field(init=False)
    journal: JournalStore = field(init=False)

    def __post_init__(self) -> None:
        self.directory = Path(self.directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.snapshot = JsonSnapshotStore(self.directory / f"{self.name}.snapshot.json")
        self.journal = JournalStore(self.directory / f"{self.name}.journal.jsonl")

    def load(self) -> dict[str, Any] | None:
        return self.snapshot.read()

    def save(self, payload: dict[str, Any]) -> None:
        self.snapshot.write(payload)

    def record(self, event: dict[str, Any]) -> None:
        self.journal.append(event)

    def replay(self, after_seq: int = 0) -> list[dict[str, Any]]:
        return list(self.journal.replay(after_seq=after_seq))
