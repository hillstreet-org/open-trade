"""The six specialist agents.

Each agent is a pure function of a ``ContextPack``: it reads facts that code
already computed and returns narrative. None of them performs arithmetic that
matters, and none of them can reach the database, the network or a credential.

The shared five-step pipeline (implemented in ``base.Agent``) is:

    context pack -> versioned prompt -> model call -> validate -> repair once
                                                              -> deterministic
                                                                 fallback

"Model call" is pluggable. The default ``DeterministicNarrator`` produces the
same text for the same facts, which is what makes the whole layer testable and
auditable. An LLM can be dropped in without changing any agent.
"""

from __future__ import annotations


from .base import Agent, DeterministicNarrator, Narrator
from .contract import AgentResult, ContextPack

__all__ = [
    "Agent",
    "Narrator",
    "DeterministicNarrator",
    "ContextPack",
    "AgentResult",
    "MarketResearchAgent",
    "StrategyEvaluationAgent",
    "PaperTradingAgent",
    "RiskAnalysisAgent",
    "ReportingAgent",
    "SystemHealthAgent",
    "ALL_AGENTS",
]


class MarketResearchAgent(Agent):
    """Describes what the market did. Never predicts a price."""

    name = "market_research"
    prompt_version = "market-research/v1"
    input_key = "market"
    required_facts = ("symbol", "last_price", "change_pct_24h", "trend")

    def narrate(self, pack: ContextPack) -> str:
        symbol = pack.get("symbol")
        price = pack.get("last_price")
        change = pack.get("change_pct_24h")
        trend = pack.get("trend")
        quality = pack.get("data_quality", "unknown")
        return (
            f"{symbol} last traded at {price} USDT, {change}% over 24h, "
            f"trend classified as {trend}. Data quality: {quality}. "
            "This is an observation of public market data, not a forecast."
        )


class StrategyEvaluationAgent(Agent):
    """Explains a backtest that the deterministic backtester already ran."""

    name = "strategy_evaluation"
    prompt_version = "strategy-evaluation/v1"
    input_key = "strategy"
    required_facts = ("strategy_id", "total_return_pct", "max_drawdown_pct", "trades")

    def narrate(self, pack: ContextPack) -> str:
        return (
            f"Strategy {pack.get('strategy_id')} returned {pack.get('total_return_pct')}% "
            f"over {pack.get('bars')} bars with a maximum drawdown of "
            f"{pack.get('max_drawdown_pct')}% across {pack.get('trades')} simulated "
            f"round trips (win rate {pack.get('win_rate_pct')}%). "
            "Figures come from the deterministic backtester."
        )


class PaperTradingAgent(Agent):
    """Explains a simulated order and its cost breakdown."""

    name = "paper_trading"
    prompt_version = "paper-trading/v1"
    input_key = "trade"
    required_facts = ("symbol", "side", "quantity", "fill_price")

    def narrate(self, pack: ContextPack) -> str:
        return (
            f"Simulated {pack.get('side')} of {pack.get('quantity')} "
            f"{pack.get('symbol')} filled at {pack.get('fill_price')} USDT. "
            f"Fee {pack.get('fee')} USDT, slippage {pack.get('slippage')} USDT, "
            f"total cost {pack.get('total_cost')} USDT. No real order was placed."
        )


class RiskAnalysisAgent(Agent):
    """Explains risk checks. It cannot waive one."""

    name = "risk_analysis"
    prompt_version = "risk-analysis/v1"
    input_key = "risk"
    required_facts = ("equity", "max_drawdown_pct", "breaches")

    def narrate(self, pack: ContextPack) -> str:
        breaches = pack.get("breaches") or []
        if breaches:
            listed = ", ".join(str(b) for b in breaches)
            return (
                f"Risk limits breached: {listed}. Equity {pack.get('equity')} USDT, "
                f"drawdown {pack.get('max_drawdown_pct')}%. New simulated entries are "
                "blocked until the breach is acknowledged."
            )
        return (
            f"All risk checks passed. Equity {pack.get('equity')} USDT, drawdown "
            f"{pack.get('max_drawdown_pct')}%, {pack.get('open_positions')} open "
            "position(s). Limits are enforced by code, not by this narrative."
        )


class ReportingAgent(Agent):
    """Summarises a period from figures the analytics layer computed."""

    name = "reporting"
    prompt_version = "reporting/v1"
    input_key = "portfolio"
    required_facts = ("equity", "total_return_pct")

    def narrate(self, pack: ContextPack) -> str:
        # Optional facts are omitted, never rendered as the word "None": a
        # missing figure must read as absent, not as a value.
        parts = [f"Portfolio equity is {pack.get('equity')} USDT"]
        if pack.has("equity_php") and pack.has("fx_rate"):
            parts[0] += f" ({pack.get('equity_php')} PHP at {pack.get('fx_rate')} PHP/USDT)"
        parts.append(f"a total return of {pack.get('total_return_pct')}% since inception")
        extras = []
        if pack.has("sharpe"):
            extras.append(f"Sharpe {pack.get('sharpe')}")
        if pack.has("win_rate_pct"):
            extras.append(f"win rate {pack.get('win_rate_pct')}%")
        sentence = ", ".join(parts) + "."
        if extras:
            sentence += " " + ", ".join(extras) + "."
        return sentence + " All figures are simulated."


class SystemHealthAgent(Agent):
    """Reports component health honestly, including 'unknown'."""

    name = "system_health"
    prompt_version = "system-health/v1"
    input_key = "health"
    required_facts = ("api_status",)

    def narrate(self, pack: ContextPack) -> str:
        return (
            f"API {pack.get('api_status')}, database {pack.get('db_status', 'unknown')}, "
            f"market feed {pack.get('feed_level', 'unknown')}, scheduler "
            f"{pack.get('scheduler_status', 'unknown')}. "
            f"Degradation: {pack.get('degradation', 'none')}."
        )


ALL_AGENTS: tuple[type[Agent], ...] = (
    MarketResearchAgent,
    StrategyEvaluationAgent,
    PaperTradingAgent,
    RiskAnalysisAgent,
    ReportingAgent,
    SystemHealthAgent,
)
