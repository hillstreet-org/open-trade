"""Deterministic backtester.

Same inputs -> byte-identical output. That is the product's core promise, so the
backtester is written to be boring: no wall-clock reads, no randomness, no
floating point in the accounting path, and a stable iteration order.

Strategy interface: a callable that receives a read-only view of history up to
and including the current bar and returns a target exposure. It cannot see the
future because it is never given it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable, Protocol, Sequence

from .engine import SimulationEngine
from .fees import FeeModel, SlippageModel
from .models import EquityPoint, Side
from .money import D, ZERO, q2
from .performance import PerformanceAnalyzer, PerformanceMetrics


@dataclass(slots=True)
class Bar:
    """Minimal bar the strategy sees. Deliberately no future fields."""

    timestamp: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


class Strategy(Protocol):
    """A strategy decides on the *next* bar's open, using history so far."""

    def __call__(self, history: Sequence[Bar], position_qty: Decimal) -> "Signal": ...


@dataclass(slots=True)
class Signal:
    """Target exposure as a fraction of equity, 0..1. Simple and unambiguous."""

    target_weight: Decimal = ZERO
    reason: str = ""


@dataclass(slots=True)
class BacktestConfig:
    symbol: str
    interval: str = "1h"
    initial_capital: Decimal = D("8.55")  # ~PHP 500 at 58.50
    fee_model: FeeModel = field(default_factory=FeeModel)
    slippage_model: SlippageModel = field(default_factory=SlippageModel)
    depth_notional: Decimal | None = None
    warmup_bars: int = 20


@dataclass(slots=True)
class BacktestResult:
    config: BacktestConfig
    equity_curve: list[EquityPoint]
    metrics: PerformanceMetrics
    trades: list[dict[str, Any]]
    final_equity: Decimal
    bars_processed: int
    started_at: datetime | None = None
    finished_at: datetime | None = None
    simulated: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.config.symbol,
            "interval": self.config.interval,
            "initial_capital": str(self.config.initial_capital),
            "final_equity": str(self.final_equity),
            "bars_processed": self.bars_processed,
            "equity_curve": [p.to_dict() for p in self.equity_curve],
            "metrics": self.metrics.to_dict(),
            "trades": self.trades,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "simulated": True,
        }


class Backtester:
    """Replays a candle series through the simulation engine."""

    def __init__(self, config: BacktestConfig) -> None:
        self.config = config

    def run(self, candles: Sequence[Any], strategy: Strategy) -> BacktestResult:
        cfg = self.config
        engine = SimulationEngine(
            initial_capital=cfg.initial_capital,
            fee_model=cfg.fee_model,
            slippage_model=cfg.slippage_model,
        )
        bars = [
            Bar(
                timestamp=c.open_time,
                open=D(c.open),
                high=D(c.high),
                low=D(c.low),
                close=D(c.close),
                volume=D(c.volume),
            )
            for c in candles
        ]
        if not bars:
            metrics = PerformanceAnalyzer().analyze([], cfg.initial_capital)
            return BacktestResult(cfg, [], metrics, [], cfg.initial_capital, 0)

        equity_curve: list[EquityPoint] = []
        history: list[Bar] = []

        for i, bar in enumerate(bars):
            history.append(bar)
            if i < cfg.warmup_bars:
                equity_curve.append(
                    EquityPoint(
                        timestamp=bar.timestamp,
                        equity=engine.portfolio.cash,
                        cash=engine.portfolio.cash,
                        positions_value=ZERO,
                    )
                )
                continue

<<<<<<< HEAD
            # Record the equity at THIS bar's close before acting on the
            # signal. The signal is executed at the next bar's open, so a
            # point recorded after the rebalance would contain a fill that
            # has not happened yet at this timestamp - one bar of look-ahead
            # in the curve that feeds every metric.
=======
            # Decide on the close of bar i, execute at the open of bar i+1.
            # This is the only honest way to avoid look-ahead bias.
            signal = strategy(history, engine.portfolio.position(cfg.symbol).quantity)
            if i + 1 < len(bars):
                next_open = bars[i + 1].open
                self._rebalance(engine, signal, next_open)

>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
            snap = engine.snapshot({cfg.symbol: bar.close})
            equity_curve.append(
                EquityPoint(
                    timestamp=bar.timestamp,
                    equity=snap.equity,
                    cash=snap.cash,
                    positions_value=snap.positions_value,
                )
            )

<<<<<<< HEAD
            # Decide on the close of bar i, execute at the open of bar i+1.
            # This is the only honest way to avoid look-ahead bias.
            signal = strategy(history, engine.portfolio.position(cfg.symbol).quantity)
            if i + 1 < len(bars):
                next_open = bars[i + 1].open
                self._rebalance(engine, signal, next_open)

=======
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
        final = engine.snapshot({cfg.symbol: bars[-1].close})
        metrics = PerformanceAnalyzer().analyze(equity_curve, cfg.initial_capital, engine.trades)
        return BacktestResult(
            config=cfg,
            equity_curve=equity_curve,
            metrics=metrics,
            trades=[t.to_dict() for t in engine.trades],
            final_equity=final.equity,
            bars_processed=len(bars),
            started_at=bars[0].timestamp,
            finished_at=bars[-1].timestamp,
        )

    def _rebalance(self, engine: SimulationEngine, signal: Signal, price: Decimal) -> None:
        cfg = self.config
        snap = engine.snapshot({cfg.symbol: price})
        target_value = q2(snap.equity * signal.target_weight)
        pos = engine.portfolio.position(cfg.symbol)
        current_value = q2(pos.quantity * price)
        delta = q2(target_value - current_value)

        # Ignore dust: a rebalance smaller than 1% of equity is noise, and
        # trading it would just burn fees.
        if abs(delta) < q2(snap.equity * Decimal("0.01")):
            return

        if delta > ZERO:
            # Cap at what the cash can actually pay for, fees and slippage
            # included, otherwise a 100%-weight signal is always rejected.
            qty = min(delta / price, engine.max_affordable_quantity(
                symbol=cfg.symbol, reference_price=price, depth_notional=cfg.depth_notional
            ))
            if qty > ZERO:
                engine.submit_order(
                    symbol=cfg.symbol,
                    side=Side.BUY,
                    quantity=qty,
                    reference_price=price,
                    depth_notional=cfg.depth_notional,
                )
        else:
            qty = min(pos.quantity, (-delta) / price)
            if qty > ZERO:
                engine.submit_order(
                    symbol=cfg.symbol,
                    side=Side.SELL,
                    quantity=qty,
                    reference_price=price,
                    depth_notional=cfg.depth_notional,
                )


# -- reference strategies ---------------------------------------------------


def sma_crossover(fast: int = 10, slow: int = 30) -> Callable[[Sequence[Bar], Decimal], Signal]:
    """Classic SMA crossover. Long when fast > slow, flat otherwise."""

    def strategy(history: Sequence[Bar], position_qty: Decimal) -> Signal:
        if len(history) < slow:
            return Signal(ZERO, "warmup")
        fast_avg = sum((b.close for b in history[-fast:]), ZERO) / Decimal(fast)
        slow_avg = sum((b.close for b in history[-slow:]), ZERO) / Decimal(slow)
        if fast_avg > slow_avg:
            return Signal(Decimal("1"), f"SMA{fast} above SMA{slow}")
        return Signal(ZERO, f"SMA{fast} below SMA{slow}")

    return strategy


def buy_and_hold() -> Callable[[Sequence[Bar], Decimal], Signal]:
    def strategy(history: Sequence[Bar], position_qty: Decimal) -> Signal:
        return Signal(Decimal("1"), "buy and hold")

    return strategy


def momentum(
    lookback: int = 24, threshold: Decimal = Decimal("0.02")
) -> Callable[[Sequence[Bar], Decimal], Signal]:
    """Long when trailing return exceeds ``threshold``, flat otherwise."""

    def strategy(history: Sequence[Bar], position_qty: Decimal) -> Signal:
        if len(history) <= lookback:
            return Signal(ZERO, "warmup")
        past = history[-lookback - 1].close
        if past <= ZERO:
            return Signal(ZERO, "invalid history")
        ret = (history[-1].close - past) / past
        if ret > threshold:
            return Signal(Decimal("1"), f"momentum {ret:.4f}")
        return Signal(ZERO, f"momentum {ret:.4f}")

    return strategy
