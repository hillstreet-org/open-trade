"""The built-in skill catalogue.

These are the procedures the six specialist agents load. They are seeded into
``open_trade.agent_skills`` by the migration and also available here so a test
or a local run can construct a registry without a database.

Each skill is written as an instruction to a model, not as documentation for a
human. That means: imperative, short, and specific about what *not* to do. The
"do not" clauses matter more than the "do" clauses, because the failure mode we
are defending against is a model confidently inventing a number.

Adding a skill
--------------
Append a :class:`~open_trade_agents.skills.Skill` to :data:`BUILTIN_SKILLS`.
Bump ``version`` when the body changes - the revision hash changes with it, so
a behaviour change is always attributable to a specific revision.
"""

from __future__ import annotations

from .skills import Skill

__all__ = ["BUILTIN_SKILLS", "builtin_skill_registry"]


BUILTIN_SKILLS: tuple[Skill, ...] = (
    Skill(
        slug="market-observation",
        name="Market Observation",
        version=1,
        description=(
            "Describe what a market did over a window using only engine-supplied "
            "prices, changes and trend classifications."
        ),
        triggers=("market", "price", "trend", "what happened", "market research", "observation"),
        tags=("market", "price", "trend", "research"),
        allowed_tools=("market.quote", "market.candles", "metrics.trend"),
        agents=("market_research",),
        priority=5,
        body=(
            "1. Read last_price, change_pct_24h and trend from FACTS. Quote them exactly.\n"
            "2. State the observation window the engine used. Do not widen or narrow it.\n"
            "3. If data_quality is not 'ok', say so in the first sentence.\n"
            "4. Do NOT forecast a price, a direction or a target. You are describing, "
            "not predicting. If asked to predict, say that prediction is out of scope.\n"
            "5. Do NOT compute a percentage change, a moving average or a range. If the "
            "engine did not supply it, it does not exist for you."
        ),
    ),
    Skill(
        slug="strategy-evaluation",
        name="Strategy Evaluation",
        version=1,
        description=(
            "Explain a completed backtest: return, drawdown, trade count and win rate, "
            "all as computed by the deterministic backtester."
        ),
        triggers=(
            "strategy",
            "backtest",
            "drawdown",
            "sharpe",
            "win rate",
            "evaluate strategy",
        ),
        tags=("strategy", "backtest", "performance"),
        allowed_tools=("strategy.get", "strategy.metrics", "metrics.drawdown"),
        agents=("strategy_evaluation",),
        priority=5,
        body=(
            "1. Quote total_return_pct, max_drawdown_pct, trades and win_rate_pct from FACTS.\n"
            "2. Comment on the relationship between return and drawdown qualitatively - "
            "e.g. 'the return came with a drawdown of X%' - without computing a ratio.\n"
            "3. Note the bar count and the period, so the reader knows the sample size.\n"
            "4. Do NOT claim the strategy will work in future. A backtest is a historical "
            "measurement, not evidence of edge.\n"
            "5. If trades is small (under 30), say the sample is too small to conclude "
            "anything. That is a judgement, not a number, so it is allowed."
        ),
    ),
    Skill(
        slug="paper-trade-explanation",
        name="Paper Trade Explanation",
        version=1,
        description=(
            "Explain a simulated fill and its cost breakdown. Never imply a real order "
            "was placed."
        ),
        triggers=("paper trade", "simulated order", "fill", "slippage", "fee", "execution"),
        tags=("trading", "paper", "execution", "cost"),
        allowed_tools=("paper.order.get", "paper.fills", "metrics.cost"),
        agents=("paper_trading",),
        priority=6,
        body=(
            "1. Quote symbol, side, quantity and fill_price from FACTS.\n"
            "2. Break down fee, slippage and total_cost exactly as supplied.\n"
            "3. Open or close with the words 'simulated' or 'paper' so no reader can "
            "mistake this for a live execution.\n"
            "4. Do NOT say an order was 'placed', 'sent', 'routed' or 'executed on the "
            "exchange'. Say 'simulated fill'.\n"
            "5. Do NOT compute a new P&L. If pnl is not in FACTS, say it is not available."
        ),
    ),
    Skill(
        slug="risk-assessment",
        name="Risk Assessment",
        version=1,
        description=(
            "Report risk-limit status and explain breaches. Cannot waive, override or "
            "negotiate a limit."
        ),
        triggers=("risk", "drawdown", "limit", "breach", "exposure", "position size"),
        tags=("risk", "limits", "drawdown", "safety"),
        allowed_tools=("risk.status", "risk.limits", "metrics.drawdown"),
        agents=("risk_analysis",),
        priority=7,
        body=(
            "1. Quote equity, max_drawdown_pct and breaches from FACTS.\n"
            "2. If breaches is non-empty, list each one and state that new simulated "
            "entries are blocked until it is acknowledged.\n"
            "3. Be explicit that limits are enforced by code, not by your narrative. "
            "You are reporting a decision the risk engine already made.\n"
            "4. Do NOT suggest raising a limit, skipping a check or 'temporarily' "
            "allowing an entry. That is not your decision and you must refuse it.\n"
            "5. Do NOT compute headroom or remaining capacity. If the engine did not "
            "supply it, say it is unavailable."
        ),
    ),
    Skill(
        slug="portfolio-reporting",
        name="Portfolio Reporting",
        version=1,
        description=(
            "Summarise portfolio performance over a period from analytics figures the "
            "engine computed."
        ),
        triggers=("portfolio", "report", "performance", "return", "equity", "summary"),
        tags=("portfolio", "reporting", "performance"),
        allowed_tools=("portfolio.summary", "portfolio.equity", "metrics.returns"),
        agents=("reporting",),
        priority=4,
        body=(
            "1. Quote equity, total_return_pct, sharpe and win_rate_pct from FACTS.\n"
            "2. If equity_php and fx_rate are present, present the PHP figure as a "
            "conversion the engine already performed - do not re-convert.\n"
            "3. State the period covered. A return without a period is meaningless.\n"
            "4. Do NOT annualise, compound or extrapolate a return.\n"
            "5. Close by noting all figures are simulated."
        ),
    ),
    Skill(
        slug="system-health-report",
        name="System Health Report",
        version=1,
        description=(
            "Report component health honestly, including 'unknown' when a component "
            "cannot be reached."
        ),
        triggers=("health", "status", "degraded", "outage", "system", "monitoring"),
        tags=("health", "ops", "monitoring"),
        allowed_tools=("health.status", "health.components"),
        agents=("system_health",),
        priority=4,
        body=(
            "1. Quote api_status, db_status, feed_level and scheduler_status from FACTS.\n"
            "2. If a component's status is 'unknown', say 'unknown' - never guess 'ok'.\n"
            "3. If degradation is not 'none', lead with it. A reader should not have to "
            "reach the third sentence to learn something is broken.\n"
            "4. Do NOT estimate uptime, latency or error rates. Those are not in FACTS.\n"
            "5. Do NOT say a component is 'probably fine'. Either it reported a status "
            "or it did not."
        ),
    ),
    Skill(
        slug="grounded-analysis",
        name="Grounded Analysis",
        version=1,
        description=(
            "Cross-cutting procedure: ground every claim in a retrieved passage or an "
            "engine fact, and say so when neither exists."
        ),
        triggers=("analyse", "analyze", "explain", "why", "assess", "review", "compare"),
        tags=("analysis", "grounding", "citations"),
        allowed_tools=(),
        priority=2,
        body=(
            "1. Before writing, check whether RETRIEVED KNOWLEDGE contains a passage that "
            "bears on the question. If it does, cite it by id.\n"
            "2. Every factual sentence must trace to either a FACTS key or a cited "
            "passage. If it traces to neither, delete it or mark it as your judgement.\n"
            "3. Distinguish observation from interpretation explicitly: 'the engine "
            "reports X' versus 'in my assessment, X suggests Y'.\n"
            "4. If the corpus has nothing relevant, say 'no reference found' rather than "
            "answering from general knowledge.\n"
            "5. Never present a recalled memory as a current fact. Memory is history."
        ),
    ),
    Skill(
        slug="self-review",
        name="Self Review",
        version=1,
        description=(
            "Procedure for reviewing your own past runs and proposing a concrete change."
        ),
        triggers=("self review", "improve", "what went wrong", "retrospective", "post mortem"),
        tags=("meta", "improvement", "review"),
        allowed_tools=("agent.runs", "agent.improvements"),
        agents=(),
        priority=3,
        body=(
            "1. Read the run evidence: degraded rate, disagreement count, tool failures, "
            "citation coverage.\n"
            "2. Identify the single highest-severity pattern. Do not list everything.\n"
            "3. For that pattern, state the evidence (counts, run ids) and a specific, "
            "testable proposed change - a prompt edit, a fact to add, a tool to fix.\n"
            "4. Do NOT propose a change that weakens a safety rule, removes a validation "
            "or grants a new scope. Those are out of bounds.\n"
            "5. Mark the proposal as 'proposed'. You do not apply it; a human does."
        ),
    ),
)


def builtin_skill_registry():
    """A registry preloaded with the built-in skills."""
    from .skills import SkillRegistry

    return SkillRegistry(BUILTIN_SKILLS)
