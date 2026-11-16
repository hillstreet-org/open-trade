"""Append-only ledger.

Every cash movement is a line. The ledger is the audit trail for the virtual
account: if the portfolio and the ledger disagree, the ledger wins and the
portfolio is rebuilt from it.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Iterable

from .models import LedgerEntry, LedgerEntryType
from .money import ZERO, q2


class Ledger:
    """Ordered, append-only list of cash movements."""

    def __init__(self, entries: Iterable[LedgerEntry] | None = None) -> None:
        self._entries: list[LedgerEntry] = list(entries or [])
        self._seq = self._entries[-1].seq if self._entries else 0

    def __len__(self) -> int:
        return len(self._entries)

    def __iter__(self):
        return iter(self._entries)

    @property
    def entries(self) -> list[LedgerEntry]:
        return list(self._entries)

    @property
    def balance(self) -> Decimal:
        return self._entries[-1].balance_after if self._entries else ZERO

    def append(
        self,
        entry_type: LedgerEntryType,
        amount: Decimal,
        *,
        symbol: str | None = None,
        quantity: Decimal | None = None,
        reference: str | None = None,
        memo: str = "",
    ) -> LedgerEntry:
        self._seq += 1
        new_balance = q2(self.balance + amount)
        entry = LedgerEntry(
            seq=self._seq,
            entry_type=entry_type,
            amount=q2(amount),
            balance_after=new_balance,
            symbol=symbol,
            quantity=quantity,
            reference=reference,
            memo=memo,
        )
        self._entries.append(entry)
        return entry

    def total_of(self, entry_type: LedgerEntryType) -> Decimal:
        return q2(sum((e.amount for e in self._entries if e.entry_type is entry_type), ZERO))

    def to_list(self) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self._entries]

    @classmethod
    def from_list(cls, raw: list[dict[str, Any]]) -> "Ledger":
        return cls(LedgerEntry.from_dict(r) for r in raw)
