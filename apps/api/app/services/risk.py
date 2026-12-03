"""Risk engine.

Runs on a schedule and before every order. It is deliberately simple and
rule-based: a paper-trading app needs guardrails that are explainable, not a
model. Each rule produces a ``RiskEvent`` row so the dashboard can show history
rather than a single opaque "risk score".
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from open_trade_simulation.money import D, ZERO, q2
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import EquitySnapshot, Position, RiskEvent
from .settings_service import SimParams

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RiskCheck:
    rule: str
    severity: str
    message: str
    observed: Decimal | None = None
    threshold: Decimal | None = None
    passed: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
            "observed": str(self.observed) if self.observed is not None else None,
            "threshold": str(self.threshold) if self.threshold is not None else None,
            "passed": self.passed,
        }


class RiskEngine:
    """Evaluates the configured risk rules against current account state."""

    def __init__(
        self,
        *,
        max_position_pct: float | Decimal | None = None,
        max_daily_loss_pct: float | Decimal | None = None,
        max_drawdown_pct: float | Decimal | None = None,
        max_open_positions: int | None = None,
    ) -> None:
        # ``is None`` rather than ``or``: a limit of 0 is a legitimate value
        # ("no position allowed") and must not silently fall back to the
        # deployment default.
        self.max_position_pct = D(
            str(max_position_pct if max_position_pct is not None else settings.risk_max_position_pct)
        )
        self.max_daily_loss_pct = D(
            str(
                max_daily_loss_pct
                if max_daily_loss_pct is not None
                else settings.risk_max_daily_loss_pct
            )
        )
        self.max_drawdown_pct = D(
            str(
                max_drawdown_pct
                if max_drawdown_pct is not None
                else settings.risk_max_drawdown_pct
            )
        )
        self.max_open_positions = (
            max_open_positions
            if max_open_positions is not None
            else settings.risk_max_open_positions
        )

    @classmethod
    def from_params(cls, params: SimParams) -> RiskEngine:
        """Build the gate from the user's saved Settings page values.

        This is the link that makes the Settings page real: the same numbers a
        user saves are the ones that reject an oversized simulated order.
        """
        return cls(
            max_position_pct=params.max_position_pct,
            max_daily_loss_pct=params.max_daily_loss_pct,
            max_drawdown_pct=params.max_drawdown_pct,
            max_open_positions=params.max_open_positions,
        )

    def evaluate(
        self,
        *,
        equity: Decimal,
        positions: list[Position],
        prices: dict[str, Decimal],
        peak_equity: Decimal | None = None,
        day_start_equity: Decimal | None = None,
    ) -> list[RiskCheck]:
        checks: list[RiskCheck] = []

        # 1. Concentration: no single position may exceed the cap.
        if equity > ZERO:
            for pos in positions:
                if pos.quantity <= ZERO:
                    continue
                price = prices.get(pos.symbol, pos.last_mark)
                value = q2(pos.quantity * price)
                pct = q2(value / equity * Decimal("100"))
                checks.append(
                    RiskCheck(
                        rule="position_concentration",
                        severity="warning" if pct > self.max_position_pct else "info",
                        message=(
                            f"{pos.symbol} is {pct}% of equity "
                            f"(limit {self.max_position_pct}%)"
                        ),
                        observed=pct,
                        threshold=self.max_position_pct,
                        passed=pct <= self.max_position_pct,
                    )
                )

        # 2. Open position count.
        open_count = sum(1 for p in positions if p.quantity > ZERO)
        checks.append(
            RiskCheck(
                rule="max_open_positions",
                severity="warning" if open_count > self.max_open_positions else "info",
                message=f"{open_count} open positions (limit {self.max_open_positions})",
                observed=Decimal(open_count),
                threshold=Decimal(self.max_open_positions),
                passed=open_count <= self.max_open_positions,
            )
        )

        # 3. Daily loss limit.
        if day_start_equity and day_start_equity > ZERO:
            change_pct = q2((equity - day_start_equity) / day_start_equity * Decimal("100"))
            breached = change_pct < -self.max_daily_loss_pct
            checks.append(
                RiskCheck(
                    rule="daily_loss_limit",
                    severity="critical" if breached else "info",
                    message=f"today's P&L is {change_pct}% (limit -{self.max_daily_loss_pct}%)",
                    observed=change_pct,
                    threshold=-self.max_daily_loss_pct,
                    passed=not breached,
                )
            )

        # 4. Drawdown from peak.
        if peak_equity and peak_equity > ZERO:
            dd = q2((peak_equity - equity) / peak_equity * Decimal("100"))
            breached = dd > self.max_drawdown_pct
            checks.append(
                RiskCheck(
                    rule="max_drawdown",
                    severity="critical" if breached else "info",
                    message=f"drawdown {dd}% from peak (limit {self.max_drawdown_pct}%)",
                    observed=dd,
                    threshold=self.max_drawdown_pct,
                    passed=not breached,
                )
            )

        # 5. Cash floor: warn when nearly fully invested.
        if equity > ZERO:
            invested = sum(
                (p.quantity * prices.get(p.symbol, p.last_mark) for p in positions), ZERO
            )
            cash_pct = q2((equity - invested) / equity * Decimal("100"))
            checks.append(
                RiskCheck(
                    rule="cash_buffer",
                    severity="warning" if cash_pct < Decimal("5") else "info",
                    message=f"cash buffer is {cash_pct}% of equity",
                    observed=cash_pct,
                    threshold=Decimal("5"),
                    passed=cash_pct >= Decimal("5"),
                )
            )

        return checks

    def pre_trade_check(
        self,
        *,
        equity: Decimal,
        order_notional: Decimal,
        open_positions: int,
<<<<<<< HEAD
        side: str | None = None,
        current_position_notional: Decimal | None = None,
    ) -> RiskCheck:
        """Gate applied before a manual or agent order is accepted.

        ``side`` and ``current_position_notional`` let the gate tell a
        risk-increasing order from a risk-reducing one. Without them the
        concentration and position-count limits were applied to the *gross
        order size*, so a SELL that closed or trimmed a position was refused
        for being "too large" - the one order that can only lower exposure was
        the one the risk gate blocked. A position that had grown past the cap
        could never be sold down, and at the open-position limit a sell that
        would free a slot was refused.

        A sell is now gated on the position that *remains* after it, and never
        on the position-count limit (a sell cannot open a position). A buy, or
        an order whose side is unknown, is gated exactly as before.
        """
=======
    ) -> RiskCheck:
        """Gate applied before a manual or agent order is accepted."""
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
        if equity <= ZERO:
            return RiskCheck(
                rule="pre_trade_equity",
                severity="critical",
                message="account has no equity",
                passed=False,
            )
        pct = q2(order_notional / equity * Decimal("100"))
<<<<<<< HEAD

        if side == "sell":
            # A sell can only reduce exposure, so the limit that matters is the
            # size of the position left behind, not the size of the order. An
            # unknown current position is treated as zero: the simulation
            # engine rejects an oversell, so this cannot create exposure.
            remaining = max(
                ZERO, (current_position_notional or ZERO) - order_notional
            )
            remaining_pct = q2(remaining / equity * Decimal("100"))
            if remaining_pct > self.max_position_pct:
                return RiskCheck(
                    rule="pre_trade_concentration",
                    severity="critical",
                    message=(
                        f"position would still be {remaining_pct}% of equity after "
                        f"this sell, above the {self.max_position_pct}% limit"
                    ),
                    observed=remaining_pct,
                    threshold=self.max_position_pct,
                    passed=False,
                )
            return RiskCheck(
                rule="pre_trade",
                severity="info",
                message=(
                    f"sell reduces the position to {remaining_pct}% of equity, "
                    "within limits"
                ),
                observed=remaining_pct,
                threshold=self.max_position_pct,
                passed=True,
            )

=======
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
        if pct > self.max_position_pct:
            return RiskCheck(
                rule="pre_trade_concentration",
                severity="critical",
                message=(
                    f"order would be {pct}% of equity, above the {self.max_position_pct}% limit"
                ),
                observed=pct,
                threshold=self.max_position_pct,
                passed=False,
            )
        if open_positions >= self.max_open_positions:
            return RiskCheck(
                rule="pre_trade_position_count",
                severity="critical",
                message=(
                    f"already at {open_positions} open positions "
                    f"(limit {self.max_open_positions})"
                ),
                observed=Decimal(open_positions),
                threshold=Decimal(self.max_open_positions),
                passed=False,
            )
        return RiskCheck(
            rule="pre_trade",
            severity="info",
            message=f"order is {pct}% of equity, within limits",
            observed=pct,
            threshold=self.max_position_pct,
            passed=True,
        )


def record_checks(db: Session, account_id: str, checks: list[RiskCheck]) -> int:
    """Persist only the checks that are not informational."""
    written = 0
    for check in checks:
        if check.severity == "info" and check.passed:
            continue
        db.add(
            RiskEvent(
                account_id=account_id,
                severity=check.severity,
                rule=check.rule,
                message=check.message,
                observed_value=check.observed,
                threshold_value=check.threshold,
            )
        )
        written += 1
    db.flush()
    return written


def peak_and_day_start(db: Session, account_id: str) -> tuple[Decimal | None, Decimal | None]:
    """Peak equity ever, and equity at the start of the current UTC day."""
    rows = list(
        db.scalars(
            select(EquitySnapshot)
            .where(EquitySnapshot.account_id == account_id)
            .order_by(EquitySnapshot.as_of.asc())
        )
    )
    if not rows:
        return None, None
    peak = max((r.equity for r in rows), default=None)
    today = datetime.now(timezone.utc).date()
    day_rows = [r for r in rows if r.as_of.date() == today]
    day_start = day_rows[0].equity if day_rows else rows[-1].equity
    return peak, day_start
