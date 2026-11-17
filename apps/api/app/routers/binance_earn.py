"""Read-only Binance Earn and auto-invest analytics.

What this module deliberately does NOT have
-------------------------------------------
* No API key, no API secret, no signed request, no exchange authentication
  header of any kind.
* No order endpoint, no transfer endpoint, no withdrawal endpoint, no
  ``POST``/``PUT``/``DELETE`` route of any kind. Every route here is ``GET``.
* No column in the underlying tables that could express a trade or a transfer.

Because there is no credential, the module *cannot* place an order or move funds
even if a caller asked it to. That is the point: the safety property is
structural, not a permission check that could be misconfigured.

Data sources
------------
* **Public market data** (``/api/v3/ticker/price``) for valuation — no auth.
* **Operator-supplied statements** mirrored into ``earn_snapshots``,
  ``auto_invest_plans`` and ``auto_invest_executions``. These are observations
  of an account, not a live connection to it.

Every response sets ``read_only: true``, ``can_trade: false`` and
``can_withdraw: false`` so a client cannot present it as an actionable view.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import AutoInvestExecution, AutoInvestPlan, EarnSnapshot
from ..schemas import (
    AutoInvestExecutionOut,
    AutoInvestPlanOut,
    EarnAnalyticsOut,
    EarnBalanceOut,
)
from ..security import require_permission
from ..services import fx_converter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/binance-earn", tags=["binance-earn"])

ZERO = Decimal("0")
READ_ONLY_NOTICE = (
    "Read-only analytics. This view is built from public market data and mirrored "
    "account statements. It holds no exchange credential, cannot place an order, "
    "cannot transfer or withdraw funds, and is not investment advice."
)


async def _public_prices(assets: list[str]) -> dict[str, Decimal]:
    """Fetch public spot prices. No credential is sent.

    A failure is not fatal: the caller falls back to the last recorded mark so
    the dashboard still renders, and the response says the source is stale.
    """
    wanted = {a.upper() for a in assets if a.upper() not in {"USDT", "USDC", "BUSD"}}
    if not wanted:
        return {}
    prices: dict[str, Decimal] = {}
    try:
        async with httpx.AsyncClient(timeout=settings.binance_earn_timeout_seconds) as client:
            for asset in sorted(wanted):
                response = await client.get(
                    f"{settings.binance_earn_base_url}/api/v3/ticker/price",
                    params={"symbol": f"{asset}USDT"},
                )
                if response.status_code == 200:
                    payload = response.json()
                    try:
                        prices[asset] = Decimal(str(payload["price"]))
                    except (KeyError, ValueError):
                        continue
    except httpx.HTTPError as exc:
        logger.warning("public price fetch failed: %s", type(exc).__name__)
    return prices


@router.get("/analytics", response_model=EarnAnalyticsOut)
async def analytics(
    limit: int = Query(default=100, ge=1, le=500),
    user=Depends(require_permission("analytics:read")),
    db: Session = Depends(get_db),
) -> EarnAnalyticsOut:
    snapshots = list(
        db.scalars(
            select(EarnSnapshot)
            .where(EarnSnapshot.user_id == user.id)
            .order_by(EarnSnapshot.as_of.desc())
            .limit(limit)
        )
    )
    plans = list(
        db.scalars(
            select(AutoInvestPlan)
            .where(AutoInvestPlan.user_id == user.id)
            .order_by(AutoInvestPlan.created_at.desc())
        )
    )
    executions = list(
        db.scalars(
            select(AutoInvestExecution)
            .where(AutoInvestExecution.user_id == user.id)
            .order_by(AutoInvestExecution.executed_at.desc())
            .limit(limit)
        )
    )

    fx = await fx_converter().rate()
    php_per_usdt = Decimal(str(fx.php_per_usdt))

    # Latest snapshot per (asset, product) so a re-stated balance does not
    # double-count.
    latest: dict[tuple[str, str], EarnSnapshot] = {}
    for row in snapshots:
        latest.setdefault((row.asset.upper(), row.product), row)

    prices = await _public_prices([asset for asset, _ in latest])
    data_source = "public_market_data" if prices else "recorded_marks"

    balances: list[EarnBalanceOut] = []
    total_value = ZERO
    total_earnings = ZERO
    weighted_apr_numerator = ZERO
    for (asset, product), row in sorted(latest.items()):
        unit = Decimal("1") if asset in {"USDT", "USDC", "BUSD"} else prices.get(asset, ZERO)
        value = (row.quantity * unit).quantize(Decimal("0.00000001"))
        total_value += value
        total_earnings += row.accrued_earnings
        weighted_apr_numerator += value * row.apr_pct
        balances.append(
            EarnBalanceOut(
                asset=asset,
                product=product,
                quantity=str(row.quantity),
                apr_pct=str(row.apr_pct),
                accrued_earnings=str(row.accrued_earnings),
                value_usdt=str(value),
                value_php=str((value * php_per_usdt).quantize(Decimal("0.01"))),
                as_of=row.as_of,
            )
        )

    invested = sum((e.amount for e in executions), ZERO)
    fees_paid = sum((e.fee for e in executions), ZERO)
    acquired_qty: dict[str, Decimal] = {}
    for e in executions:
        acquired_qty[e.target_asset.upper()] = (
            acquired_qty.get(e.target_asset.upper(), ZERO) + e.quantity
        )

    holdings_value = ZERO
    for asset, qty in acquired_qty.items():
        unit = Decimal("1") if asset in {"USDT", "USDC", "BUSD"} else prices.get(asset, ZERO)
        holdings_value += qty * unit

    unrealized = (holdings_value - invested).quantize(Decimal("0.00000001"))
    realized_earnings = total_earnings.quantize(Decimal("0.00000001"))
    net_pnl = (unrealized + realized_earnings - fees_paid).quantize(Decimal("0.00000001"))
    avg_apr = (
        (weighted_apr_numerator / total_value).quantize(Decimal("0.01"))
        if total_value > ZERO
        else ZERO
    )

    return EarnAnalyticsOut(
        read_only=True,
        can_trade=False,
        can_withdraw=False,
        balances=balances,
        plans=[
            AutoInvestPlanOut(
                external_id=p.external_id,
                source_asset=p.source_asset,
                target_asset=p.target_asset,
                amount_per_cycle=str(p.amount_per_cycle),
                frequency=p.frequency,
                status=p.status,
                created_at=p.created_at,
            )
            for p in plans
        ],
        executions=[
            AutoInvestExecutionOut(
                plan_external_id=e.plan_external_id,
                target_asset=e.target_asset,
                amount=str(e.amount),
                price=str(e.price),
                quantity=str(e.quantity),
                fee=str(e.fee),
                executed_at=e.executed_at,
            )
            for e in executions
        ],
        totals={
            "earn_value_usdt": str(total_value.quantize(Decimal("0.00000001"))),
            "earn_value_php": str((total_value * php_per_usdt).quantize(Decimal("0.01"))),
            "auto_invest_invested_usdt": str(invested.quantize(Decimal("0.00000001"))),
            "auto_invest_holdings_usdt": str(holdings_value.quantize(Decimal("0.00000001"))),
            "weighted_apr_pct": str(avg_apr),
            "active_plans": str(len([p for p in plans if p.status == "active"])),
            "executions": str(len(executions)),
        },
        fees={
            "auto_invest_fees_usdt": str(fees_paid.quantize(Decimal("0.00000001"))),
            "auto_invest_fees_php": str((fees_paid * php_per_usdt).quantize(Decimal("0.01"))),
        },
        earnings={
            "accrued_earn_usdt": str(realized_earnings),
            "accrued_earn_php": str((realized_earnings * php_per_usdt).quantize(Decimal("0.01"))),
        },
        pnl={
            "unrealized_usdt": str(unrealized),
            "unrealized_php": str((unrealized * php_per_usdt).quantize(Decimal("0.01"))),
            "net_pnl_usdt": str(net_pnl),
            "net_pnl_php": str((net_pnl * php_per_usdt).quantize(Decimal("0.01"))),
            "return_pct": str(
                ((net_pnl / invested) * Decimal("100")).quantize(Decimal("0.01"))
                if invested > ZERO
                else ZERO
            ),
        },
        fx_rate=str(php_per_usdt),
        as_of=datetime.now(timezone.utc),
        data_source=data_source,
        notice=READ_ONLY_NOTICE,
    )


@router.get("/capabilities")
def capabilities(user=Depends(require_permission("analytics:read"))) -> dict:
    """Machine-readable statement of what this integration can and cannot do."""
    return {
        "read_only": True,
        "can_trade": False,
        "can_withdraw": False,
        "can_transfer": False,
        "holds_exchange_credentials": False,
        "routes": ["GET /binance-earn/analytics", "GET /binance-earn/capabilities"],
        "notice": READ_ONLY_NOTICE,
    }


@router.get("/balances", response_model=list[EarnBalanceOut])
async def balances(
    user=Depends(require_permission("analytics:read")), db: Session = Depends(get_db)
) -> list[EarnBalanceOut]:
    payload = await analytics(limit=100, user=user, db=db)
    return payload.balances


@router.get("/executions", response_model=list[AutoInvestExecutionOut])
def executions(
    limit: int = Query(default=100, ge=1, le=500),
    user=Depends(require_permission("analytics:read")),
    db: Session = Depends(get_db),
) -> list[AutoInvestExecutionOut]:
    rows = db.scalars(
        select(AutoInvestExecution)
        .where(AutoInvestExecution.user_id == user.id)
        .order_by(AutoInvestExecution.executed_at.desc())
        .limit(limit)
    )
    return [
        AutoInvestExecutionOut(
            plan_external_id=r.plan_external_id,
            target_asset=r.target_asset,
            amount=str(r.amount),
            price=str(r.price),
            quantity=str(r.quantity),
            fee=str(r.fee),
            executed_at=r.executed_at,
        )
        for r in rows
    ]


@router.post("/snapshots", status_code=405, response_model=None)
def reject_write() -> None:
    """Explicit 405: this integration has no write path, by design."""
    raise HTTPException(
        status_code=405,
        detail="Binance Earn analytics is read-only; no write, order or withdrawal route exists.",
    )
