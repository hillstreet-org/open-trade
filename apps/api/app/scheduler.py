"""Background scheduler.

A single asyncio task per process. It does three things on independent
intervals: mark-to-market snapshots, risk evaluation, and draining the agent
event queue. Every job is wrapped so one failure never kills the loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select

from .config import settings
from .db import SessionLocal
from .models import AgentEvent, TradingAccount
from .services import auto_trade, fx_converter, market_service
from .services import trading as trading_svc
from .services.agent import AgentEventQueue, AgentOrchestrator, reap_stale_runs
from .services.risk import RiskEngine, peak_and_day_start, record_checks

logger = logging.getLogger(__name__)


class Scheduler:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self.last_snapshot_at: datetime | None = None
        self.last_risk_at: datetime | None = None
        self.last_queue_at: datetime | None = None
        self.last_reap_at: datetime | None = None
        self.last_auto_trade_at: datetime | None = None
        self.auto_trade_cycles = 0
        self.auto_trade_orders = 0
        self.runs = 0
        self.errors = 0
        self.reaped_runs = 0

    async def start(self) -> None:
        if not settings.scheduler_enabled:
            logger.info("scheduler disabled by configuration")
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._loop(), name="open-trade-scheduler")
        logger.info("scheduler started (tick=%ss)", settings.scheduler_tick_seconds)

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        last_snapshot = 0.0
        last_risk = 0.0
        while not self._stop.is_set():
            now = asyncio.get_event_loop().time()
            try:
                await self._reap_runs()
                # Enqueue first, then drain, so a due cycle runs in this tick.
                await self._auto_trade()
                await self._drain_queue()
                if now - last_snapshot >= settings.scheduler_snapshot_interval_seconds:
                    await self._snapshot_all()
                    last_snapshot = now
                if now - last_risk >= settings.scheduler_risk_interval_seconds:
                    await self._evaluate_risk()
                    last_risk = now
                self.runs += 1
            except Exception:  # noqa: BLE001
                self.errors += 1
                logger.exception("scheduler tick failed")
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=settings.scheduler_tick_seconds)

    async def _reap_runs(self) -> None:
        """Close out agent runs orphaned by a killed process (DEF-3 backstop)."""
        db = SessionLocal()
        try:
            reaped = reap_stale_runs(db)
            db.commit()
            if reaped:
                self.reaped_runs += len(reaped)
            self.last_reap_at = datetime.now(timezone.utc)
        except Exception:  # noqa: BLE001
            db.rollback()
            raise
        finally:
            db.close()

    async def _prices(self, symbols: list[str]) -> dict[str, Decimal]:
        out: dict[str, Decimal] = {}
        for symbol in symbols:
            try:
                out[symbol] = Decimal(str(await market_service().get_price(symbol)))
            except Exception:  # noqa: BLE001
                continue
        return out

    async def _snapshot_all(self) -> None:
        db = SessionLocal()
        try:
            fx = await fx_converter().rate()
            accounts = list(db.scalars(select(TradingAccount).where(TradingAccount.is_active.is_(True))))
            for account in accounts:
                engine = trading_svc.load_engine(account)
                symbols = [p.symbol for p in engine.portfolio.open_positions()]
                prices = await self._prices(symbols)
                trading_svc.write_equity_snapshot(db, account, engine, prices, fx.php_per_usdt)
                trading_svc.sync_account_from_engine(db, account, engine)
            db.commit()
            self.last_snapshot_at = datetime.now(timezone.utc)
        except Exception:  # noqa: BLE001
            db.rollback()
            raise
        finally:
            db.close()

    async def _evaluate_risk(self) -> None:
        db = SessionLocal()
        try:
            accounts = list(db.scalars(select(TradingAccount).where(TradingAccount.is_active.is_(True))))
            for account in accounts:
                engine = trading_svc.load_engine(account)
                positions = list(engine.portfolio.positions.values())
                prices = await self._prices([p.symbol for p in positions if p.is_open])
                snap = engine.snapshot(prices)
                peak, day_start = peak_and_day_start(db, account.id)
                checks = RiskEngine().evaluate(
                    equity=snap.equity,
<<<<<<< HEAD
                    # The engine's Position objects carry exactly the fields the
                    # rules read (symbol, quantity, last_mark), so they can be
                    # passed straight through. Passing ``[]`` here silently
                    # disabled the two position-based rules
                    # (position_concentration, cash_buffer) on the scheduled
                    # path, so a concentrated book raised no RiskEvent.
                    positions=positions,
=======
                    positions=[],  # engine positions are not ORM rows; see below
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
                    prices=prices,
                    peak_equity=peak,
                    day_start_equity=day_start,
                )
                record_checks(db, account.id, checks)
            db.commit()
            self.last_risk_at = datetime.now(timezone.utc)
        except Exception:  # noqa: BLE001
            db.rollback()
            raise
        finally:
            db.close()

    async def _drain_queue(self) -> None:
        db = SessionLocal()
        try:
            queue = AgentEventQueue(db, worker_id="scheduler")
            processed = 0
            while processed < 5:
                event = queue.claim_next()
                if event is None:
                    break
                try:
                    await self._handle_event(db, event)
                    queue.complete(event)
                except Exception as exc:  # noqa: BLE001
                    queue.fail(event, str(exc))
                processed += 1
            db.commit()
            self.last_queue_at = datetime.now(timezone.utc)
        except Exception:  # noqa: BLE001
            db.rollback()
            raise
        finally:
            db.close()

    async def _handle_event(self, db, event: AgentEvent) -> None:
        if event.event_type == auto_trade.AUTO_TRADE_EVENT:
            result = await auto_trade.run_cycle_for_user(
                db, user_id=event.user_id, market=_SchedulerMarketView(), force=True
            )
            self.auto_trade_cycles += 1
            self.auto_trade_orders += result.executed
            logger.info(
                "auto-trade cycle for %s: %s (%d executed)",
                event.user_id,
                result.reason,
                result.executed,
            )
        elif event.event_type == "agent.cycle":
            account = db.scalar(
                select(TradingAccount).where(
                    TradingAccount.user_id == event.user_id, TradingAccount.is_active.is_(True)
                )
            )
            if account is None:
                raise ValueError("no active account for event")
            orchestrator = AgentOrchestrator(db)
            await orchestrator.run_cycle(
                user_id=event.user_id,
                account=account,
                market=_SchedulerMarketView(),
                trigger="scheduled",
                objective=event.payload.get("objective", ""),
            )
        else:
            logger.info("ignoring unknown agent event type %s", event.event_type)

    async def _auto_trade(self) -> None:
        """Queue an automated paper-trading cycle for every user who is due.

        This only *enqueues*; the existing ``_drain_queue`` runs the work. That
        matters, because the queue already provides the properties the loop
        needs — claim locking so two workers cannot run the same cycle,
        at-least-once delivery, exponential backoff and a dead-letter state.

        Idempotency: ``enqueue_due_users`` skips a user who already has a
        queued or running cycle, and ``_due`` skips one whose last cycle is
        newer than their configured interval. A slow cycle can therefore never
        stack up behind itself.

        Nothing here touches an exchange. Real-money trading is not enabled by
        this job and no setting can enable it.
        """
        db = SessionLocal()
        try:
            queued = auto_trade.enqueue_due_users(db)
            db.commit()
            if queued:
                logger.info("queued %d automated paper-trade cycle(s)", queued)
            self.last_auto_trade_at = datetime.now(timezone.utc)
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("auto-trade enqueue failed")
        finally:
            db.close()

    def status(self) -> dict:
        return {
            "enabled": settings.scheduler_enabled,
            "running": self._task is not None and not self._task.done(),
            "tick_seconds": settings.scheduler_tick_seconds,
            "runs": self.runs,
            "errors": self.errors,
            "last_snapshot_at": self.last_snapshot_at.isoformat() if self.last_snapshot_at else None,
            "last_risk_at": self.last_risk_at.isoformat() if self.last_risk_at else None,
            "last_queue_at": self.last_queue_at.isoformat() if self.last_queue_at else None,
            "last_reap_at": self.last_reap_at.isoformat() if self.last_reap_at else None,
            "reaped_runs": self.reaped_runs,
            "auto_trade": {
                "last_run_at": (
                    self.last_auto_trade_at.isoformat() if self.last_auto_trade_at else None
                ),
                "cycles": self.auto_trade_cycles,
                "orders": self.auto_trade_orders,
                "simulated": True,
                "live_trading": False,
            },
        }


class _SchedulerMarketView:
    """Adapter between the scheduler and the market-data service.

    ``run_cycle_for_user`` calls ``get_candles(symbol, interval, limit)`` and
    ``get_price(symbol)``. This view previously exposed only ``price`` and
    ``closes``, so every scheduled cycle raised ``AttributeError`` and the
    automated strategy could never evaluate a single symbol -- the loop looked
    "enabled" while placing nothing. Both spellings are kept so either caller
    works.
    """

    async def get_price(self, symbol: str) -> Decimal:
        return Decimal(str(await market_service().get_price(symbol)))

    async def get_candles(self, symbol: str, interval: str = "1h", limit: int = 48):
        return await market_service().get_candles(symbol, interval, limit=limit)

    # Backwards-compatible aliases.
    async def price(self, symbol: str) -> Decimal:
        return await self.get_price(symbol)

    async def closes(self, symbol: str, limit: int) -> list[Decimal]:
        candles = await self.get_candles(symbol, "1h", limit)
        return [Decimal(str(c.close)) for c in candles]


scheduler = Scheduler()
