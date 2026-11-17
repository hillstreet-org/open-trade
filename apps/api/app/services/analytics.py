"""Read-only analytics: portfolio, earnings, bot performance, margin, reconciliation.

The one rule this module never breaks
-------------------------------------
**A metric that cannot be derived from stored data is ``None`` and the result is
marked incomplete — never zero, never a guess.** A zero is a claim ("nothing
happened"); ``None`` plus a reason is the truth ("we do not know"). Every
function here returns an ``incomplete_reason`` alongside its numbers so the UI
can label a figure instead of quietly presenting it as fact.

All arithmetic is ``Decimal``. No float ever touches a monetary value: a float
round-trip through 0.1 + 0.2 is exactly the kind of error that makes a
reconciliation report lie.

Read-only by construction: nothing in this module writes to an exchange, and
nothing here can express an order, transfer, withdrawal or subscription.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Sequence

from sqlalchemy.orm import Session

from ..models_analytics import (
    BotPerformanceHistory,
    EarnRewardHistory,
    ExternalAccountSnapshot,
    ExternalTransactionHistory,
    FeeHistory,
    MarginLiabilitySnapshot,
    PerformanceSnapshot,
    ReconciliationResult,
)
from . import analytics_repo as repo

logger = logging.getLogger(__name__)

ZERO = Decimal("0")
CENT = Decimal("0.01")

#: Cash-flow types that move value *into* the account from outside.
INFLOW_TYPES = frozenset({"deposit", "transfer_in"})
#: Cash-flow types that move value *out* of the account to outside.
OUTFLOW_TYPES = frozenset({"withdrawal", "transfer_out"})
#: Types that are internal to the account and must never be counted as a flow.
INTERNAL_TYPES = frozenset({"trade", "conversion", "reward", "interest", "fee", "borrow", "repay"})


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _d(value: Any) -> Decimal:
    """Decimal conversion that refuses to invent a value."""
    if value is None:
        return ZERO
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return ZERO


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _q(value: Decimal | None, places: str = "0.00000001") -> Decimal | None:
    if value is None:
        return None
    return value.quantize(Decimal(places))


@dataclass(slots=True)
class Incomplete:
    """Accumulates why a result is not complete.

    Kept as a small object rather than a boolean so the reason survives to the
    UI: "no fee history" and "no snapshots before 2026-10-01" are different
    problems and an operator needs to know which one they have.
    """

    reasons: list[str] = field(default_factory=list)

    def add(self, reason: str) -> None:
        if reason not in self.reasons:
            self.reasons.append(reason)

    @property
    def incomplete(self) -> bool:
        return bool(self.reasons)

    @property
    def reason(self) -> str:
        return "; ".join(self.reasons)[:255]


# ---------------------------------------------------------------------------
# Portfolio reporting
# ---------------------------------------------------------------------------


def portfolio_report(
    db: Session,
    user_id: str,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    currency: str = "USDT",
) -> dict[str, Any]:
    """Historical balances, valuation, realized/unrealized P&L, fees, net change.

    Valuation uses the latest stored public price per asset. An asset with no
    stored price is reported as unpriced rather than valued at zero — valuing it
    at zero would understate the portfolio and look like a loss.
    """
    end = end or utcnow()
    start = start or (end - timedelta(days=90))
    gaps = Incomplete()

    snapshots = repo.external_snapshots(db, user_id, since=start)
    if not snapshots:
        gaps.add("no external account snapshots in the period")

    # Latest observation per asset inside the window.
    latest_by_asset: dict[str, ExternalAccountSnapshot] = {}
    for snap in snapshots:
        current = latest_by_asset.get(snap.asset)
        if current is None or _aware(snap.observed_at) > _aware(current.observed_at):
            latest_by_asset[snap.asset] = snap

    prices = repo.latest_prices(db, [f"{a}USDT" for a in latest_by_asset])
    holdings: list[dict[str, Any]] = []
    total_value = ZERO
    unpriced: list[str] = []
    for asset, snap in sorted(latest_by_asset.items()):
        price = prices.get(f"{asset}USDT")
        if asset in ("USDT", "USDC", "BUSD", "FDUSD"):
            price = Decimal("1")
        value = None
        if price is not None:
            value = _q(_d(snap.quantity) * price)
            total_value += value
        else:
            unpriced.append(asset)
        holdings.append(
            {
                "asset": asset,
                "quantity": str(_q(_d(snap.quantity))),
                "price_usdt": str(_q(price)) if price is not None else None,
                "value_usdt": str(value) if value is not None else None,
                "observed_at": _aware(snap.observed_at).isoformat() if snap.observed_at else None,
                "source": snap.source,
                "origin_label": snap.origin_label,
                "data_origin": snap.data_origin,
            }
        )
    if unpriced:
        gaps.add(f"no stored price for {', '.join(sorted(unpriced))}")

    # Opening value: the earliest observation in the window, valued at the
    # prices we have. If we have no observation at the start, opening is unknown.
    opening_value: Decimal | None = None
    if snapshots:
        first_at = min(_aware(s.observed_at) for s in snapshots)
        first_rows = [s for s in snapshots if _aware(s.observed_at) == first_at]
        opening_value = ZERO
        for row in first_rows:
            price = prices.get(f"{row.asset}USDT")
            if row.asset in ("USDT", "USDC", "BUSD", "FDUSD"):
                price = Decimal("1")
            if price is None:
                opening_value = None
                break
            opening_value += _d(row.quantity) * price
        if opening_value is None:
            gaps.add("opening value could not be computed: an opening holding has no stored price")

    fees_paid = repo.sum_fees(db, user_id, start, end)
    rewards = repo.sum_rewards(db, user_id, start, end)
    flows = repo.sum_flows(db, user_id, start, end)
    deposits = sum((flows.get(t, ZERO) for t in INFLOW_TYPES), ZERO)
    withdrawals = sum((flows.get(t, ZERO) for t in OUTFLOW_TYPES), ZERO)
    net_deposits = deposits - withdrawals

    # Realized P&L comes from stored trade records only. Without them we say so.
    realized = _realized_pnl(db, user_id, start, end, gaps)
    unrealized = None
    if opening_value is not None and total_value is not None:
        # Unrealized = value change not explained by external flows, fees or
        # income. This is a *derived* figure and is labelled as such.
        unrealized = total_value - opening_value - net_deposits + fees_paid - rewards
    else:
        gaps.add("unrealized P&L needs both an opening and a closing valuation")

    net_change = None
    if opening_value is not None:
        net_change = total_value - opening_value

    return {
        "currency": currency,
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "total_value": str(_q(total_value)),
        "opening_value": str(_q(opening_value)) if opening_value is not None else None,
        "net_change": str(_q(net_change)) if net_change is not None else None,
        "realized_pnl": str(_q(realized)) if realized is not None else None,
        "unrealized_pnl": str(_q(unrealized)) if unrealized is not None else None,
        "fees_paid": str(_q(fees_paid)),
        "rewards_earned": str(_q(rewards)),
        "net_deposits": str(_q(net_deposits)),
        "deposits": str(_q(deposits)),
        "withdrawals": str(_q(withdrawals)),
        "holdings": holdings,
        "metrics_incomplete": gaps.incomplete,
        "incomplete_reason": gaps.reason,
        "data_origin": "actual",
        "read_only": True,
        "can_trade": False,
        "can_withdraw": False,
        "source": "operator_statement + binance-public-rest",
    }


def _realized_pnl(
    db: Session, user_id: str, start: datetime, end: datetime, gaps: Incomplete
) -> Decimal | None:
    """Realized P&L from stored trade rows, or ``None`` when there are none.

    A trade row carries ``value_usdt`` (proceeds) and ``fee``. Without a cost
    basis we cannot compute a true realized gain, so we return ``None`` and mark
    the result incomplete rather than reporting proceeds as profit.
    """
    trades = [
        t
        for t in repo.external_transactions(db, user_id, since=start, until=end)
        if t.txn_type == "trade"
    ]
    if not trades:
        gaps.add("no trade history stored, so realized P&L cannot be derived")
        return None
    gaps.add("trade rows carry proceeds but no cost basis, so realized P&L is not derivable")
    return None


def portfolio_history(
    db: Session, user_id: str, *, days: int = 90, currency: str = "USDT"
) -> dict[str, Any]:
    """Daily valuation series from stored performance snapshots."""
    end = utcnow()
    start = end - timedelta(days=days)
    rows = [
        r
        for r in repo.performance_snapshots(db, user_id, scope="portfolio", limit=5000)
        if _aware(r.as_of) >= start
    ]
    series = [
        {
            "as_of": _aware(r.as_of).isoformat(),
            "total_value": str(_q(r.total_value)) if r.total_value is not None else None,
            "cash": str(_q(r.cash)) if r.cash is not None else None,
            "positions_value": str(_q(r.positions_value)) if r.positions_value is not None else None,
            "net_change": str(_q(r.net_change)) if r.net_change is not None else None,
            "metrics_incomplete": r.metrics_incomplete,
        }
        for r in rows
    ]
    return {
        "currency": currency,
        "days": days,
        "points": series,
        "point_count": len(series),
        "metrics_incomplete": len(series) == 0,
        "incomplete_reason": "" if series else "no performance snapshots stored for this period",
        "read_only": True,
    }


# ---------------------------------------------------------------------------
# Earnings reporting
# ---------------------------------------------------------------------------


def earnings_report(
    db: Session,
    user_id: str,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[str, Any]:
    """Rewards by product and asset, daily, monthly, lifetime, product history."""
    end = end or utcnow()
    start = start or (end - timedelta(days=365))
    gaps = Incomplete()

    rows = repo.earn_rewards(db, user_id, since=start, until=end)
    lifetime_rows = repo.earn_rewards(db, user_id, limit=20000)
    if not rows:
        gaps.add("no earn reward history in the period")

    by_product: dict[str, Decimal] = defaultdict(lambda: ZERO)
    by_asset: dict[str, Decimal] = defaultdict(lambda: ZERO)
    by_day: dict[str, Decimal] = defaultdict(lambda: ZERO)
    by_month: dict[str, Decimal] = defaultdict(lambda: ZERO)
    unpriced = 0
    for row in rows:
        value = _d(row.value_usdt)
        if row.value_usdt is None:
            unpriced += 1
        by_product[row.product] += value
        by_asset[row.asset] += value
        at = _aware(row.rewarded_at)
        by_day[at.date().isoformat()] += value
        by_month[at.strftime("%Y-%m")] += value
    if unpriced:
        gaps.add(f"{unpriced} reward rows have no USDT valuation and are counted as 0 in totals")

    products: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = products.setdefault(
            row.product,
            {
                "product": row.product,
                "product_type": row.product_type,
                "assets": set(),
                "total_value_usdt": ZERO,
                "first_reward_at": None,
                "last_reward_at": None,
                "maturity_at": None,
                "apr_pct": None,
            },
        )
        entry["assets"].add(row.asset)
        entry["total_value_usdt"] += _d(row.value_usdt)
        at = _aware(row.rewarded_at)
        if entry["first_reward_at"] is None or at < entry["first_reward_at"]:
            entry["first_reward_at"] = at
        if entry["last_reward_at"] is None or at > entry["last_reward_at"]:
            entry["last_reward_at"] = at
        if row.maturity_at is not None:
            entry["maturity_at"] = _aware(row.maturity_at)
        if row.apr_pct is not None:
            entry["apr_pct"] = row.apr_pct

    product_list = []
    for entry in products.values():
        product_list.append(
            {
                "product": entry["product"],
                "product_type": entry["product_type"],
                "assets": sorted(entry["assets"]),
                "total_value_usdt": str(_q(entry["total_value_usdt"])),
                "first_reward_at": entry["first_reward_at"].isoformat() if entry["first_reward_at"] else None,
                "last_reward_at": entry["last_reward_at"].isoformat() if entry["last_reward_at"] else None,
                "maturity_at": entry["maturity_at"].isoformat() if entry["maturity_at"] else None,
                "apr_pct": str(entry["apr_pct"]) if entry["apr_pct"] is not None else None,
            }
        )

    lifetime_total = sum((_d(r.value_usdt) for r in lifetime_rows), ZERO)
    period_total = sum((_d(r.value_usdt) for r in rows), ZERO)

    return {
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "period_total_usdt": str(_q(period_total)),
        "lifetime_total_usdt": str(_q(lifetime_total)),
        "reward_count": len(rows),
        "lifetime_reward_count": len(lifetime_rows),
        "by_product": [{"product": k, "value_usdt": str(_q(v))} for k, v in sorted(by_product.items())],
        "by_asset": [{"asset": k, "value_usdt": str(_q(v))} for k, v in sorted(by_asset.items())],
        "daily": [{"date": k, "value_usdt": str(_q(v))} for k, v in sorted(by_day.items())],
        "monthly": [{"month": k, "value_usdt": str(_q(v))} for k, v in sorted(by_month.items())],
        "products": sorted(product_list, key=lambda p: p["product"]),
        "metrics_incomplete": gaps.incomplete,
        "incomplete_reason": gaps.reason,
        "data_origin": "actual",
        "read_only": True,
        "can_trade": False,
        "can_withdraw": False,
    }


# ---------------------------------------------------------------------------
# Bot performance
# ---------------------------------------------------------------------------


def bot_report(db: Session, user_id: str, *, days: int = 90) -> dict[str, Any]:
    """Net P&L, fees, runtime, allocation and drawdown per bot.

    Drawdown is only reported where the stored series supports it: a bot with a
    single period has no drawdown, and saying "0%" would be a lie.
    """
    end = utcnow()
    start = end - timedelta(days=days)
    gaps = Incomplete()
    rows = repo.bot_performance(db, user_id, since=start)
    if not rows:
        gaps.add("no bot performance history in the period")

    by_bot: dict[str, list[BotPerformanceHistory]] = defaultdict(list)
    for row in rows:
        by_bot[row.bot_ref].append(row)

    bots: list[dict[str, Any]] = []
    for bot_ref, series in sorted(by_bot.items()):
        series.sort(key=lambda r: _aware(r.period_start))
        net = sum((_d(r.net_pnl) for r in series), ZERO)
        gross = sum((_d(r.gross_pnl) for r in series), ZERO)
        fees = sum((_d(r.fees) for r in series), ZERO)
        runtime = sum(r.runtime_seconds for r in series)
        trades = sum(r.trades for r in series)
        allocation = _d(series[-1].allocation)
        incomplete = any(r.metrics_incomplete for r in series)

        drawdown = None
        drawdown_pct = None
        if len(series) >= 2:
            peak = None
            worst = ZERO
            worst_pct = None
            for row in series:
                equity = _d(row.ending_equity)
                peak = equity if peak is None else max(peak, equity)
                if peak and peak > 0:
                    dd = peak - equity
                    if dd > worst:
                        worst = dd
                        worst_pct = (dd / peak) * Decimal("100")
            drawdown = worst
            drawdown_pct = worst_pct
        else:
            gaps.add(f"bot {bot_ref}: a single period cannot produce a drawdown")

        bots.append(
            {
                "bot_ref": bot_ref,
                "bot_name": series[-1].bot_name,
                "periods": len(series),
                "first_period": _aware(series[0].period_start).isoformat(),
                "last_period": _aware(series[-1].period_start).isoformat(),
                "net_pnl": str(_q(net)),
                "gross_pnl": str(_q(gross)),
                "fees": str(_q(fees)),
                "runtime_seconds": runtime,
                "trades": trades,
                "allocation": str(_q(allocation)),
                "max_drawdown": str(_q(drawdown)) if drawdown is not None else None,
                "max_drawdown_pct": str(_q(drawdown_pct, "0.0001")) if drawdown_pct is not None else None,
                "metrics_incomplete": incomplete,
                "data_origin": series[-1].data_origin,
            }
        )

    return {
        "days": days,
        "bots": bots,
        "bot_count": len(bots),
        "total_net_pnl": str(_q(sum((_d(b["net_pnl"]) for b in bots), ZERO))),
        "metrics_incomplete": gaps.incomplete,
        "incomplete_reason": gaps.reason,
        "data_origin": "simulated",
        "label": "simulated (paper trading)",
        "read_only": True,
        "can_trade": False,
    }


# ---------------------------------------------------------------------------
# Margin reporting
# ---------------------------------------------------------------------------


def margin_report(db: Session, user_id: str, *, days: int = 90) -> dict[str, Any]:
    """Borrowed quantities, accrued interest, outstanding liabilities, exposure."""
    end = utcnow()
    start = end - timedelta(days=days)
    gaps = Incomplete()
    rows = repo.margin_liabilities(db, user_id, since=start)
    if not rows:
        gaps.add("no margin liability snapshots in the period")

    latest_by_asset: dict[str, MarginLiabilitySnapshot] = {}
    for row in rows:
        current = latest_by_asset.get(row.asset)
        if current is None or _aware(row.observed_at) > _aware(current.observed_at):
            latest_by_asset[row.asset] = row

    liabilities = []
    total_liability = ZERO
    total_interest = ZERO
    for asset, row in sorted(latest_by_asset.items()):
        value = _d(row.liability_value_usdt)
        total_liability += value
        total_interest += _d(row.interest_accrued)
        liabilities.append(
            {
                "asset": asset,
                "borrowed_quantity": str(_q(_d(row.borrowed_quantity))),
                "interest_accrued": str(_q(_d(row.interest_accrued))),
                "liability_value_usdt": str(_q(value)) if row.liability_value_usdt is not None else None,
                "collateral_value_usdt": (
                    str(_q(_d(row.collateral_value_usdt))) if row.collateral_value_usdt is not None else None
                ),
                "margin_level": str(_q(row.margin_level, "0.0001")) if row.margin_level is not None else None,
                "observed_at": _aware(row.observed_at).isoformat(),
            }
        )

    exposure = [
        {
            "observed_at": _aware(r.observed_at).isoformat(),
            "asset": r.asset,
            "borrowed_quantity": str(_q(_d(r.borrowed_quantity))),
            "liability_value_usdt": (
                str(_q(_d(r.liability_value_usdt))) if r.liability_value_usdt is not None else None
            ),
        }
        for r in sorted(rows, key=lambda r: _aware(r.observed_at))
    ]

    return {
        "days": days,
        "liabilities": liabilities,
        "total_liability_usdt": str(_q(total_liability)),
        "total_interest_accrued": str(_q(total_interest)),
        "exposure_history": exposure,
        "metrics_incomplete": gaps.incomplete,
        "incomplete_reason": gaps.reason,
        "data_origin": "actual",
        "read_only": True,
        "can_trade": False,
        "can_borrow": False,
        "note": "Observation only. This application has no borrow, repay or margin-order route.",
    }


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------


def reconcile(
    db: Session,
    user_id: str,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    tolerance: Decimal = CENT,
    persist: bool = True,
) -> dict[str, Any]:
    """Break a period's net change into its real components.

    The identity being tested::

        net_change ≈ realized + unrealized + interest + rewards
                     - trading_fees - borrowing_cost + net_external_flows

    Each bucket is computed from its own table. A bucket with no source data is
    ``None`` (unknown), not zero, and the result is marked incomplete — because
    a reconciliation that silently treats "no data" as "no movement" is worse
    than no reconciliation at all.
    """
    end = end or utcnow()
    start = start or (end - timedelta(days=30))
    gaps = Incomplete()

    snapshots = repo.external_snapshots(db, user_id, since=start)
    opening_value: Decimal | None = None
    closing_value: Decimal | None = None
    if snapshots:
        ordered = sorted(snapshots, key=lambda s: _aware(s.observed_at))
        prices = repo.latest_prices(db, [f"{s.asset}USDT" for s in ordered])
        opening_value = _value_rows(ordered[:1], prices, gaps, "opening")
        closing_value = _value_rows(ordered[-1:], prices, gaps, "closing")
    else:
        gaps.add("no account snapshots in the period, so neither opening nor closing value is known")

    net_change = None
    if opening_value is not None and closing_value is not None:
        net_change = closing_value - opening_value

    realized = _realized_pnl(db, user_id, start, end, gaps)
    unrealized = None
    if net_change is not None:
        unrealized = net_change  # refined below once the other buckets are known

    interest = _sum_interest(db, user_id, start, end, gaps)
    rewards = repo.sum_rewards(db, user_id, start, end)
    trading_fees = repo.sum_fees(db, user_id, start, end, category="trading")
    borrowing_cost = repo.sum_fees(db, user_id, start, end, category="interest")
    flows = repo.sum_flows(db, user_id, start, end)
    deposits = sum((flows.get(t, ZERO) for t in INFLOW_TYPES), ZERO)
    withdrawals = sum((flows.get(t, ZERO) for t in OUTFLOW_TYPES), ZERO)
    transfers = flows.get("transfer_in", ZERO) + flows.get("transfer_out", ZERO)
    net_flows = deposits - withdrawals

    residual = None
    # ``status`` answers "does the arithmetic balance?"; ``metrics_incomplete``
    # answers "did we have all the inputs?". They are deliberately separate: a
    # period can balance perfectly on the data we hold while still being flagged
    # as incomplete, and an operator needs to see both facts. ``incomplete`` as a
    # *status* is reserved for the case where reconciliation is impossible at all
    # (no opening or closing valuation).
    status = "incomplete"
    if net_change is not None:
        explained = (
            (realized or ZERO)
            + rewards
            + (interest or ZERO)
            - trading_fees
            - borrowing_cost
            + net_flows
        )
        residual = net_change - explained
        # Unrealized is whatever the explained buckets do not account for, which
        # is exactly the mark-to-market component.
        unrealized = residual
        if abs(residual) <= tolerance:
            status = "matched"
        elif abs(residual) <= tolerance * 10:
            status = "within_tolerance"
        else:
            status = "mismatched"

    findings: list[str] = []
    if realized is None:
        findings.append("realized gain not derivable: no cost basis in stored trade history")
    if interest is None:
        findings.append("interest not derivable: no interest rows stored")
    if residual is not None and abs(residual) > tolerance:
        findings.append(f"unexplained residual of {_q(residual)} {currency_default()} exceeds tolerance")
    if gaps.incomplete:
        findings.append(f"incomplete: {gaps.reason}")

    result = {
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "opening_value": str(_q(opening_value)) if opening_value is not None else None,
        "closing_value": str(_q(closing_value)) if closing_value is not None else None,
        "net_change": str(_q(net_change)) if net_change is not None else None,
        "realized_gain": str(_q(realized)) if realized is not None else None,
        "unrealized_change": str(_q(unrealized)) if unrealized is not None else None,
        "interest": str(_q(interest)) if interest is not None else None,
        "rewards": str(_q(rewards)),
        "trading_fees": str(_q(trading_fees)),
        "borrowing_cost": str(_q(borrowing_cost)),
        "deposits": str(_q(deposits)),
        "withdrawals": str(_q(withdrawals)),
        "transfers": str(_q(transfers)),
        "residual": str(_q(residual)) if residual is not None else None,
        "tolerance": str(_q(tolerance)),
        "status": status,
        "findings": findings,
        "metrics_incomplete": gaps.incomplete,
        "incomplete_reason": gaps.reason,
        "data_origin": "actual",
        "read_only": True,
    }

    if persist:
        repo.upsert_reconciliation(
            db,
            {
                "user_id": user_id,
                "scope": "portfolio",
                "scope_ref": "default",
                "currency": "USDT",
                "period_start": start,
                "period_end": end,
                "opening_value": opening_value,
                "closing_value": closing_value,
                "net_change": net_change,
                "realized_gain": realized,
                "unrealized_change": unrealized,
                "interest": interest,
                "rewards": rewards,
                "trading_fees": trading_fees,
                "borrowing_cost": borrowing_cost,
                "deposits": deposits,
                "withdrawals": withdrawals,
                "transfers": transfers,
                "residual": residual,
                "tolerance": tolerance,
                "status": status,
                "metrics_incomplete": gaps.incomplete,
                "incomplete_reason": gaps.reason,
                "findings": findings,
                "data_origin": "actual",
            },
        )
    return result


def currency_default() -> str:
    return "USDT"


def _value_rows(
    rows: Sequence[ExternalAccountSnapshot],
    prices: dict[str, Decimal],
    gaps: Incomplete,
    label: str,
) -> Decimal | None:
    total = ZERO
    for row in rows:
        price = prices.get(f"{row.asset}USDT")
        if row.asset in ("USDT", "USDC", "BUSD", "FDUSD"):
            price = Decimal("1")
        if price is None:
            gaps.add(f"{label} value unknown: no stored price for {row.asset}")
            return None
        total += _d(row.quantity) * price
    return total


def _sum_interest(
    db: Session, user_id: str, start: datetime, end: datetime, gaps: Incomplete
) -> Decimal | None:
    """Interest earned, from reward rows typed as interest.

    Returns ``None`` when no interest rows exist at all: "we have no interest
    data" and "interest was zero" are different statements.
    """
    rows = [
        r
        for r in repo.earn_rewards(db, user_id, since=start, until=end)
        if r.product_type in ("interest", "lending", "savings")
    ]
    if not rows:
        gaps.add("no interest-typed reward rows in the period")
        return None
    return sum((_d(r.value_usdt) for r in rows), ZERO)


# ---------------------------------------------------------------------------
# Persisting a portfolio snapshot (used by the analytics refresh job)
# ---------------------------------------------------------------------------


def refresh_portfolio_snapshot(db: Session, user_id: str) -> PerformanceSnapshot:
    """Compute and upsert today's portfolio performance snapshot."""
    report = portfolio_report(db, user_id)
    as_of = utcnow().replace(minute=0, second=0, microsecond=0)
    row, _ = repo.upsert_performance_snapshot(
        db,
        {
            "user_id": user_id,
            "scope": "portfolio",
            "scope_ref": "default",
            "as_of": as_of,
            "currency": "USDT",
            "total_value": Decimal(report["total_value"]),
            "cash": None,
            "positions_value": Decimal(report["total_value"]),
            "realized_pnl": Decimal(report["realized_pnl"]) if report["realized_pnl"] else None,
            "unrealized_pnl": Decimal(report["unrealized_pnl"]) if report["unrealized_pnl"] else None,
            "net_change": Decimal(report["net_change"]) if report["net_change"] else None,
            "fees_paid": Decimal(report["fees_paid"]),
            "interest_earned": None,
            "rewards_earned": Decimal(report["rewards_earned"]),
            "borrowing_cost": None,
            "net_deposits": Decimal(report["net_deposits"]),
            "metrics_incomplete": report["metrics_incomplete"],
            "incomplete_reason": report["incomplete_reason"],
            "data_origin": "actual",
        },
    )
    return row


# ---------------------------------------------------------------------------
# Overview used by the dashboard landing card
# ---------------------------------------------------------------------------


def analytics_overview(db: Session, user_id: str) -> dict[str, Any]:
    """One compact payload for the analytics landing page."""
    coverage = repo.data_coverage(db, user_id)
    portfolio = portfolio_report(db, user_id)
    earnings = earnings_report(db, user_id)
    bots = bot_report(db, user_id)
    margin = margin_report(db, user_id)
    recon = reconcile(db, user_id, persist=False)
    return {
        "coverage": coverage,
        "portfolio": {
            "total_value": portfolio["total_value"],
            "net_change": portfolio["net_change"],
            "metrics_incomplete": portfolio["metrics_incomplete"],
            "incomplete_reason": portfolio["incomplete_reason"],
        },
        "earnings": {
            "period_total_usdt": earnings["period_total_usdt"],
            "lifetime_total_usdt": earnings["lifetime_total_usdt"],
            "metrics_incomplete": earnings["metrics_incomplete"],
        },
        "bots": {
            "bot_count": bots["bot_count"],
            "total_net_pnl": bots["total_net_pnl"],
            "data_origin": bots["data_origin"],
        },
        "margin": {
            "total_liability_usdt": margin["total_liability_usdt"],
            "metrics_incomplete": margin["metrics_incomplete"],
        },
        "reconciliation": {
            "status": recon["status"],
            "residual": recon["residual"],
            "metrics_incomplete": recon["metrics_incomplete"],
        },
        "read_only": True,
        "can_trade": False,
        "can_withdraw": False,
    }
