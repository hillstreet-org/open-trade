"""Performance evaluation.

Metrics are computed from the equity curve only, so they are identical whether
they describe a backtest or a live paper account. Every ratio states its own
annualisation assumption rather than hiding it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Sequence

from .models import EquityPoint
from .money import D, ZERO, q2


@dataclass(slots=True)
class PerformanceMetrics:
    initial_equity: Decimal = ZERO
    final_equity: Decimal = ZERO
    total_return_pct: Decimal = ZERO
    max_drawdown_pct: Decimal = ZERO
    max_drawdown_abs: Decimal = ZERO
    volatility_pct: Decimal = ZERO
    sharpe_ratio: Decimal = ZERO
    sortino_ratio: Decimal = ZERO
    calmar_ratio: Decimal = ZERO
    win_rate_pct: Decimal = ZERO
    profit_factor: Decimal = ZERO
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    avg_win: Decimal = ZERO
    avg_loss: Decimal = ZERO
    best_trade: Decimal = ZERO
    worst_trade: Decimal = ZERO
    periods: int = 0
    annualisation_periods: int = 0
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "initial_equity": str(self.initial_equity),
            "final_equity": str(self.final_equity),
            "total_return_pct": str(self.total_return_pct),
            "max_drawdown_pct": str(self.max_drawdown_pct),
            "max_drawdown_abs": str(self.max_drawdown_abs),
            "volatility_pct": str(self.volatility_pct),
            "sharpe_ratio": str(self.sharpe_ratio),
            "sortino_ratio": str(self.sortino_ratio),
            "calmar_ratio": str(self.calmar_ratio),
            "win_rate_pct": str(self.win_rate_pct),
            "profit_factor": str(self.profit_factor),
            "total_trades": self.total_trades,
            "winning_trades": self.winning_trades,
            "losing_trades": self.losing_trades,
            "avg_win": str(self.avg_win),
            "avg_loss": str(self.avg_loss),
            "best_trade": str(self.best_trade),
            "worst_trade": str(self.worst_trade),
            "periods": self.periods,
            "annualisation_periods": self.annualisation_periods,
            "notes": self.notes,
            "simulated": True,
        }


class PerformanceAnalyzer:
    """Computes risk/return metrics from an equity curve."""

    def __init__(self, *, risk_free_rate: float = 0.0, periods_per_year: int = 365 * 24) -> None:
        self.risk_free_rate = risk_free_rate
        self.periods_per_year = periods_per_year

    def analyze(
        self,
        equity_curve: Sequence[EquityPoint],
        initial_capital: Decimal,
        trades: Sequence[Any] | None = None,
    ) -> PerformanceMetrics:
        metrics = PerformanceMetrics(
            initial_equity=q2(initial_capital),
            annualisation_periods=self.periods_per_year,
        )
        if not equity_curve:
            metrics.notes.append("no equity observations")
            return metrics

        equities = [float(p.equity) for p in equity_curve]
        metrics.periods = len(equities)
        metrics.final_equity = q2(equity_curve[-1].equity)

        if initial_capital > ZERO:
            metrics.total_return_pct = q2(
                (metrics.final_equity - initial_capital) / initial_capital * Decimal("100")
            )

        # --- drawdown -----------------------------------------------------
        peak = equities[0]
        max_dd_abs = 0.0
        max_dd_pct = 0.0
        for value in equities:
            peak = max(peak, value)
            if peak > 0:
                dd_abs = peak - value
                dd_pct = dd_abs / peak
                if dd_pct > max_dd_pct:
                    max_dd_pct = dd_pct
                    max_dd_abs = dd_abs
        metrics.max_drawdown_pct = q2(Decimal(str(max_dd_pct * 100)))
        metrics.max_drawdown_abs = q2(Decimal(str(max_dd_abs)))

        # --- returns ------------------------------------------------------
        returns: list[float] = []
        for prev, cur in zip(equities, equities[1:]):
            if prev > 0:
                returns.append((cur - prev) / prev)

        if len(returns) >= 2:
            mean = sum(returns) / len(returns)
            variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
            stdev = math.sqrt(variance)
            metrics.volatility_pct = q2(
                Decimal(str(stdev * math.sqrt(self.periods_per_year) * 100))
            )
            rf_per_period = self.risk_free_rate / self.periods_per_year
            if stdev > 0:
                sharpe = (mean - rf_per_period) / stdev * math.sqrt(self.periods_per_year)
                metrics.sharpe_ratio = q2(Decimal(str(sharpe)))
            downside = [r for r in returns if r < rf_per_period]
            if downside:
<<<<<<< HEAD
                # Downside deviation is the root-mean-square of the shortfalls
                # over ALL observations: a period that did not fall short
                # contributes 0 to the sum but still counts in the denominator.
                # Dividing by len(downside) instead inflates the ratio by
                # sqrt(n / n_downside), so a strategy looks better the fewer
                # losing periods it has.
                down_dev = math.sqrt(
                    sum((r - rf_per_period) ** 2 for r in downside) / len(returns)
=======
                down_dev = math.sqrt(
                    sum((r - rf_per_period) ** 2 for r in downside) / len(downside)
>>>>>>> bd72f3f (chore(deps-dev): bump tailwindcss from 3.4.19 to 4.3.5 in /apps/web)
                )
                if down_dev > 0:
                    sortino = (mean - rf_per_period) / down_dev * math.sqrt(self.periods_per_year)
                    metrics.sortino_ratio = q2(Decimal(str(sortino)))
            if max_dd_pct > 0 and len(returns) >= 30:
                growth = 1 + float(metrics.total_return_pct) / 100
                if growth > 0:
                    annual_return = growth ** (self.periods_per_year / len(returns)) - 1
                    # Clamp: with a handful of observations the annualised figure
                    # is meaningless and can overflow Decimal's exponent range.
                    ratio = annual_return / max_dd_pct
                    if math.isfinite(ratio) and abs(ratio) < 1e6:
                        metrics.calmar_ratio = q2(Decimal(str(ratio)))
                    else:
                        metrics.notes.append("calmar suppressed: too few periods to annualise")
            elif max_dd_pct > 0:
                metrics.notes.append("calmar suppressed: fewer than 30 return observations")
        else:
            metrics.notes.append("too few observations for risk ratios")

        # --- trade stats --------------------------------------------------
        if trades:
            pnls = [
                D(t["realized_pnl"]) if isinstance(t, dict) else D(t.realized_pnl) for t in trades
            ]
            wins = [p for p in pnls if p > ZERO]
            losses = [p for p in pnls if p < ZERO]
            metrics.total_trades = len(pnls)
            metrics.winning_trades = len(wins)
            metrics.losing_trades = len(losses)
            if pnls:
                metrics.win_rate_pct = q2(
                    Decimal(len(wins)) / Decimal(len(pnls)) * Decimal("100")
                )
            if wins:
                metrics.avg_win = q2(sum(wins, ZERO) / Decimal(len(wins)))
                metrics.best_trade = q2(max(wins))
            if losses:
                metrics.avg_loss = q2(sum(losses, ZERO) / Decimal(len(losses)))
                metrics.worst_trade = q2(min(losses))
            gross_profit = sum(wins, ZERO)
            gross_loss = abs(sum(losses, ZERO))
            if gross_loss > ZERO:
                metrics.profit_factor = q2(gross_profit / gross_loss)
            elif gross_profit > ZERO:
                metrics.profit_factor = q2(gross_profit)
                metrics.notes.append("no losing trades; profit factor unbounded")

        return metrics
