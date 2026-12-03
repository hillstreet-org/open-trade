"""Automated paper trading.

Runs the agent decision cycle on a schedule and executes the resulting
proposals against the **simulation engine only**. This is the "automated
buy/sell" the product asks for, and the boundary is structural rather than a
flag:

* the only order call is ``SimulationEngine.submit_order`` (in-memory paper
  book), reached through ``trading_svc.execute_proposal``;
* there is no exchange client, no API key, no signed request and no withdrawal
  or transfer code anywhere in this module or its imports;
* every order is gated by the user's own Settings page limits
  (``RiskEngine.from_params``), written to the audit log, and deduplicated by
  the engine's ``client_order_id``.

Real-money trading is **not** enabled by this module and cannot be enabled by
changing a setting. Turning ``auto_trade_enabled`` on starts paper orders.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..models import AgentConfig, AgentEvent, Notification, TradingAccount
from . import settings_service
from . import trading as trading_svc
from .agent import AgentEventQueue, Proposal
from .risk import RiskEngine

logger = logging.getLogger(__name__)

# Event type used for the durable queue. Reusing the existing queue gives us
# at-least-once delivery, exponential backoff and a dead-letter state for free.
AUTO_TRADE_EVENT = "agent.auto_trade"


@dataclass(slots=True)
class AutoTradeResult:
    """What one automated cycle did, for the API and the audit log."""

    user_id: str
    account_id: str
    ran: bool = False
    reason: str = ""
    proposals: int = 0
    executed: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    order_ids: list[str] = field(default_factory=list)
    decisions: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "account_id": self.account_id,
            "ran": self.ran,
            "reason": self.reason,
            "proposals": self.proposals,
            "executed": self.executed,
            "skipped": self.skipped,
            "errors": self.errors,
            "order_ids": self.order_ids,
            "decisions": self.decisions,
            "trading_mode": "paper",
            "live_trading": False,
        }


def _symbols(values: dict) -> list[str]:
    raw = values.get("auto_trade_symbols") or ""
    if isinstance(raw, list):
        items = raw
    else:
        items = str(raw).split(",")
    return [s.strip().upper() for s in items if str(s).strip()]


def _active_symbols(values: dict) -> list[str]:
    """Symbols the loop may actually trade.

    ``auto_trade_symbols`` is the configured universe; ``auto_trade_active_symbols``
    is the subset switched on. Keeping them separate is what lets SOL/USDT sit
    configured-but-idle until someone turns it on, without editing code.
    """
    configured = _symbols(values)
    active_raw = values.get("auto_trade_active_symbols")
    if not active_raw:
        return configured
    active = {
        s.strip().upper()
        for s in (active_raw if isinstance(active_raw, list) else str(active_raw).split(","))
        if str(s).strip()
    }
    return [s for s in configured if s in active]


def _all_in(values: dict) -> bool:
    """Whether each new position takes the whole available balance."""
    return bool(values.get("auto_trade_all_in", True))


def _lookback(values: dict) -> int:
    try:
        return max(10, min(200, int(values.get("auto_trade_lookback", 48))))
    except (TypeError, ValueError):
        return 48


def _band_pct(values: dict) -> Decimal:
    """How far below the recent mean counts as "low" (and above as "high")."""
    try:
        return Decimal(str(values.get("auto_trade_band_pct", 1.0)))
    except (TypeError, ValueError):
        return Decimal("1.0")


def buy_low_sell_high_signal(
<<<<<<< HEAD
    closes: list[Decimal], *, band_pct: Decimal) -> tuple[str, Decimal, Decimal]:
    """Classify the latest close against its recent mean.

    Returns ``(action, deviation_pct, mean)`` where action is ``buy``, ``sell`b
=======
    closes: list[Decimal], *, band_pct: Decimal
) -> tuple[str, Decimal, Decimal]:
    """Classify the latest close against its recent mean.

    Returns ``(action, deviation_pct, mean)`` where action is ``buy``, ``sell``
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
    or ``hold``. Deliberately simple and explainable: a paper-trading strategy
    should be auditable, not a black box. The mean is the reference; a close
    more than ``band_pct`` below it is "low", more than ``band_pct`` above it is
    "high".

    This is a *signal generator only*. It never places an order - the caller
    passes the result through the risk gate and the simulation engine.
    """
    if len(closes) < 5:
        return "hold", Decimal("0"), Decimal("0")
    window = closes[-min(len(closes), 200) :]
    mean = sum(window, Decimal("0")) / Decimal(len(window))
    if mean <= 0:
        return "hold", Decimal("0"), mean
    deviation = (window[-1] - mean) / mean * Decimal("100")
    if deviation <= -band_pct:
        return "buy", deviation, mean
    if deviation >= band_pct:
        return "sell", deviation, mean
    return "hold", deviation, mean


def _due(db: Session, user_id: str, values: dict) -> bool:
    """Has enough time passed since the last automated cycle?"""
    try:
        interval = int(values.get("auto_trade_interval_seconds", 900))
    except (TypeError, ValueError):
        interval = 900
    interval = max(60, interval)

    last = db.scalar(
        select(AgentEvent.created_at)
        .where(
            AgentEvent.user_id == user_id,
            AgentEvent.event_type == AUTO_TRADE_EVENT,
            AgentEvent.status == "done",
        )
        .order_by(AgentEvent.created_at.desc())
        .limit(1)
    )
    if last is None:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - last >= timedelta(seconds=interval)


def _notify(db: Session, user_id: str, title: str, body: str, link: str | None = None) -> None:
    db.add(
        Notification(
            user_id=user_id,
            category="trading",
            severity="info",
            title=title[:160],
            body=body,
            link=link,
        )
    )


async def run_cycle_for_user(
    db: Session,
    *,
    user_id: str,
    market,
    force: bool = False,
) -> AutoTradeResult:
    """One automated decision + execution cycle for a single user.

    Returns a result object rather than raising: a single user's failure must
    not stop the loop for everyone else.
    """
    account = db.scalar(
        select(TradingAccount).where(
            TradingAccount.user_id == user_id, TradingAccount.is_active.is_(True)
        )
    )
    if account is None:
        return AutoTradeResult(user_id=user_id, account_id="", reason="no active account")

    result = AutoTradeResult(user_id=user_id, account_id=account.id)

    values = settings_service.all_for(db, user_id)
    if not values.get("auto_trade_enabled"):
        result.reason = "auto trading is off"
        return result

    cfg = db.scalar(select(AgentConfig).where(AgentConfig.user_id == user_id))
    if cfg is not None and cfg.kill_switch:
        result.reason = "kill switch engaged"
        return result
    if cfg is not None and not cfg.enabled:
        result.reason = "agent is disabled"
        return result

    if not force and not _due(db, user_id, values):
        result.reason = "not due yet"
        return result

    params = settings_service.params_for(db, user_id)
    engine = trading_svc.load_engine(account, params)
    risk = RiskEngine.from_params(params)

    # Daily-loss and drawdown gates run before any new exposure is taken.
    from .risk import peak_and_day_start

    peak, day_start = peak_and_day_start(db, account.id)
    snapshot = engine.snapshot({})
    pre_checks = risk.evaluate(
        equity=snapshot.equity,
        positions=[],
        prices={},
        peak_equity=peak,
        day_start_equity=day_start,
    )
    blocking = [c for c in pre_checks if not c.passed and c.severity == "critical"]
    if blocking:
        result.reason = f"risk gate: {blocking[0].message}"
        _notify(
            db,
            user_id,
            "Automated trading paused by a risk limit",
            f"{blocking[0].message}. No new paper orders were placed.",
            "/risk",
        )
        record_audit(
            db,
            action="auto_trade.blocked",
            user_id=user_id,
            actor="scheduler",
            resource_type="account",
            resource_id=account.id,
            detail={"reason": blocking[0].message, "trading_mode": "paper"},
        )
        db.flush()
        return result

    symbols = _active_symbols(values) or ["BTCUSDT", "ETHUSDT"]
    all_in = _all_in(values)
    lookback = _lookback(values)
    band = _band_pct(values)

    async def execute(proposal: Proposal, price: Decimal) -> str:
        # Re-check the per-order gate with the user's own limits. The
        # orchestrator already filters, but the gate is the authority.
        equity = engine.snapshot({proposal.symbol: price}).equity
        notional = abs(equity * proposal.target_weight)
        open_positions = sum(1 for p in engine.portfolio.positions.values() if p.is_open)
<<<<<<< HEAD
        # Pass the side and the position being traded so the gate can tell a
        # risk-reducing sell from a risk-increasing buy (see RiskEngine).
        held = engine.portfolio.position(proposal.symbol)
        check = risk.pre_trade_check(
            equity=equity,
            order_notional=notional,
            open_positions=open_positions,
            side=proposal.action,
            current_position_notional=abs(held.quantity * price),
=======
        check = risk.pre_trade_check(
            equity=equity, order_notional=notional, open_positions=open_positions
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
        )
        if not check.passed:
            raise ValueError(check.message)
        row = trading_svc.execute_proposal(
            db,
            account,
            engine,
            symbol=proposal.symbol,
            target_weight=proposal.target_weight,
            price=price,
            strategy_id=proposal.strategy_id,
            source="auto",
        )
        return row.id

    # --- buy-low / sell-high, evaluated per symbol -------------------------
    #
    # The strategy is deterministic and runs before the agent: the agent may
    # explain or veto, but the numbers come from the engine. Each symbol is
    # evaluated independently so BTC and ETH can be in different states.
    decisions: list[dict] = []
    for symbol in symbols:
        try:
            candles = await market.get_candles(symbol, "1h", limit=lookback)
            # Candle.close is a float (it comes off the wire as JSON). Convert
            # at the boundary: the signal maths is Decimal, and mixing the two
            # raises TypeError, which is what killed every cycle in production.
            closes = [
                Decimal(str(c.close)) for c in candles if c.is_closed
            ] or [Decimal(str(c.close)) for c in candles]
            price = Decimal(str(await market.get_price(symbol)))
        except Exception as exc:  # noqa: BLE001 - one symbol must not stop the rest
            result.errors.append(f"{symbol}: market data unavailable ({exc})")
            continue

        action, deviation, mean = buy_low_sell_high_signal(closes, band_pct=band)
        pos = engine.portfolio.position(symbol)
        held = pos.quantity > 0

        # All-in sizing: a buy takes the whole available balance, a sell closes
        # the whole position. "All-in" is bounded by the user's own max-position
        # limit -- sizing to 100% when the limit is 40% would make every order
        # fail the risk gate, so the loop would never trade at all. The limit is
        # the authority; all-in means "as much as the limit permits".
        if action == "buy" and not held:
            if all_in:
                target_weight = min(Decimal("1"), params.max_position_pct / Decimal("100"))
            else:
                target_weight = Decimal("0.5")
        elif action == "sell" and held:
            target_weight = Decimal("0")
        else:
            decisions.append(
                {
                    "symbol": symbol,
                    "action": "hold",
                    "deviation_pct": str(round(deviation, 4)),
                    "mean": str(mean),
                    "price": str(price),
                    "reason": (
                        f"{action} signal but position already {'open' if held else 'flat'}"
                        if action != "hold"
                        else f"within ±{band}% of the {len(closes)}-candle mean"
                    ),
                    "executed": False,
                }
            )
            continue

        proposal = Proposal(
            symbol=symbol,
            action=action,
            target_weight=target_weight,
            # The signal is deterministic, so confidence is the strength of the
            # deviation relative to the band, capped at 1. It is recorded for
            # auditability only; it never changes sizing.
            confidence=min(
                Decimal("1"),
                (abs(deviation) / band).quantize(Decimal("0.0001"))
                if band > 0
                else Decimal("0"),
            ),
            strategy_id="buy_low_sell_high",
            rationale=(
                f"close is {deviation:.2f}% vs the {len(closes)}-candle mean "
                f"({mean:.2f}); band ±{band}%"
            ),
        )
        try:
            order_id = await execute(proposal, price)
            decisions.append(
                {
                    "symbol": symbol,
                    "action": action,
                    "deviation_pct": str(round(deviation, 4)),
                    "mean": str(mean),
                    "price": str(price),
                    "target_weight": str(target_weight),
                    "order_id": order_id,
                    "executed": True,
                }
            )
            result.order_ids.append(order_id)
        except Exception as exc:  # noqa: BLE001
            decisions.append(
                {
                    "symbol": symbol,
                    "action": action,
                    "deviation_pct": str(round(deviation, 4)),
                    "price": str(price),
                    "executed": False,
                    "reason": str(exc),
                }
            )
            result.errors.append(f"{symbol}: {exc}")

    result.ran = True
    result.proposals = len([d for d in decisions if d["action"] != "hold"])
    result.executed = len(result.order_ids)
    result.skipped = max(0, result.proposals - result.executed)
    result.reason = "completed"
    result.decisions = decisions

    if result.executed:
        _notify(
            db,
            user_id,
            f"{result.executed} paper order(s) placed",
            "Buy-low / sell-high executed against the simulation engine. "
            "No real funds moved.",
            "/trade",
        )

    record_audit(
        db,
        action="auto_trade.cycle",
        user_id=user_id,
        actor="scheduler",
        resource_type="account",
        resource_id=account.id,
        detail={
            "strategy": "buy_low_sell_high",
            "symbols": symbols,
            "all_in": all_in,
            "proposals": result.proposals,
            "executed": result.executed,
            "skipped": result.skipped,
            "decisions": decisions,
            # Recorded so a market-data outage is distinguishable from a
            # genuine "no signal" cycle. Without this, both produce an empty
            # ``decisions`` list and the failure is invisible in the audit log.
            "errors": result.errors,
            "trading_mode": "paper",
            "live_trading": False,
        },
    )
    db.flush()
    return result


def enqueue_due_users(db: Session) -> int:
    """Queue one auto-trade event per user who has it enabled and is due.

    Idempotency comes from the queue: an event already ``queued`` or
    ``running`` for that user is not enqueued again, so a slow cycle cannot
    stack up behind itself.
    """
    queue = AgentEventQueue(db, worker_id="scheduler")
    queued = 0
    users = list(
        db.scalars(
            select(TradingAccount.user_id).where(TradingAccount.is_active.is_(True)).distinct()
        )
    )
    for user_id in users:
        values = settings_service.all_for(db, user_id)
        if not values.get("auto_trade_enabled"):
            continue
        if not _due(db, user_id, values):
            continue
        pending = db.scalar(
            select(AgentEvent.id).where(
                AgentEvent.user_id == user_id,
                AgentEvent.event_type == AUTO_TRADE_EVENT,
                AgentEvent.status.in_(("queued", "running")),
            )
        )
        if pending is not None:
            continue
        queue.enqueue(user_id=user_id, event_type=AUTO_TRADE_EVENT, payload={"trading_mode": "paper"})
        queued += 1
    if queued:
        db.flush()
    return queued
