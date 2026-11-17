"""Non-transactional analytics agents.

Eight agents that **analyze, classify, notify and recommend** — and nothing else.
There is no tool in this module that can place an order, transfer funds,
withdraw, subscribe to a product or open a leveraged position. That is enforced
structurally: the ``ALLOWED_ACTIONS`` set below is the only vocabulary an agent
has, and every action in it is read-only. A test asserts that no action name
contains a mutating verb.

Each agent returns a typed ``AgentFinding`` list rather than prose, so a caller
can render, filter or alert on them without parsing English. Prose is generated
*from* the findings, never the other way round — the numbers come from the
analytics engine, not from a model.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Sequence

from sqlalchemy.orm import Session

from . import analytics
from . import analytics_repo as repo

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AgentAction(str, Enum):
    """The complete action vocabulary. Every member is read-only.

    ``RECOMMEND_INVESTIGATION`` is the strongest thing an agent can do: it asks a
    human to look. It cannot act.
    """

    ANALYZE = "analyze"
    CLASSIFY = "classify"
    NOTIFY = "notify"
    RECOMMEND_INVESTIGATION = "recommend_investigation"


#: Guard used by the test suite: no mutating verb may appear in an action name.
ALLOWED_ACTIONS: frozenset[str] = frozenset(a.value for a in AgentAction)
FORBIDDEN_ACTION_TOKENS: tuple[str, ...] = (
    "order",
    "trade",
    "buy",
    "sell",
    "transfer",
    "withdraw",
    "deposit",
    "subscribe",
    "borrow",
    "repay",
    "leverage",
    "cancel",
    "execute",
)


@dataclass(slots=True)
class AgentFinding:
    agent: str
    code: str
    severity: Severity
    message: str
    action: AgentAction = AgentAction.ANALYZE
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "code": self.code,
            "severity": self.severity.value,
            "message": self.message,
            "action": self.action.value,
            "detail": self.detail,
        }


@dataclass(slots=True)
class AgentResult:
    agent: str
    findings: list[AgentFinding]
    summary: str
    read_only: bool = True
    can_trade: bool = False
    can_withdraw: bool = False
    generated_at: datetime = field(default_factory=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "summary": self.summary,
            "findings": [f.to_dict() for f in self.findings],
            "finding_count": len(self.findings),
            "read_only": self.read_only,
            "can_trade": self.can_trade,
            "can_withdraw": self.can_withdraw,
            "generated_at": self.generated_at.isoformat(),
        }


class BaseAnalyticsAgent:
    """Common shape: analyze a tenant, emit findings, never mutate anything."""

    name: str = "base"
    description: str = ""

    def run(self, db: Session, user_id: str, **kwargs: Any) -> AgentResult:  # pragma: no cover
        raise NotImplementedError

    def _result(self, findings: list[AgentFinding], summary: str) -> AgentResult:
        return AgentResult(agent=self.name, findings=findings, summary=summary)


# ---------------------------------------------------------------------------
# 1. Market Data
# ---------------------------------------------------------------------------


class MarketDataAgent(BaseAnalyticsAgent):
    """Checks that the public feed is present, fresh and internally consistent."""

    name = "market_data"
    description = "Verifies public market data coverage, freshness and OHLC integrity."

    def run(self, db: Session, user_id: str, **kwargs: Any) -> AgentResult:
        symbols: Sequence[str] = kwargs.get("symbols") or ("BTCUSDT", "ETHUSDT")
        intervals: Sequence[str] = kwargs.get("intervals") or ("1h",)
        findings: list[AgentFinding] = []

        for symbol in symbols:
            price = repo.latest_price(db, symbol)
            if price is None:
                findings.append(
                    AgentFinding(
                        agent=self.name,
                        code="no_price",
                        severity=Severity.WARNING,
                        message=f"No stored price for {symbol}; valuation will be incomplete.",
                        action=AgentAction.RECOMMEND_INVESTIGATION,
                        detail={"symbol": symbol},
                    )
                )
            elif price <= 0:
                findings.append(
                    AgentFinding(
                        agent=self.name,
                        code="invalid_price",
                        severity=Severity.CRITICAL,
                        message=f"Stored price for {symbol} is non-positive ({price}).",
                        action=AgentAction.RECOMMEND_INVESTIGATION,
                        detail={"symbol": symbol, "price": str(price)},
                    )
                )

            for interval in intervals:
                latest = repo.latest_candle(db, symbol, interval)
                if latest is None:
                    findings.append(
                        AgentFinding(
                            agent=self.name,
                            code="no_candles",
                            severity=Severity.WARNING,
                            message=f"No candles stored for {symbol}/{interval}.",
                            action=AgentAction.RECOMMEND_INVESTIGATION,
                            detail={"symbol": symbol, "interval": interval},
                        )
                    )
                    continue
                from open_trade_market_data import evaluate_freshness

                report = evaluate_freshness(symbol, interval, latest.open_time)
                if report.status.value == "stale":
                    findings.append(
                        AgentFinding(
                            agent=self.name,
                            code="stale_series",
                            severity=Severity.WARNING,
                            message=f"{symbol}/{interval} is stale: {report.detail}",
                            action=AgentAction.NOTIFY,
                            detail=report.to_dict(),
                        )
                    )
                if latest.high < latest.low:
                    findings.append(
                        AgentFinding(
                            agent=self.name,
                            code="ohlc_invariant",
                            severity=Severity.CRITICAL,
                            message=f"{symbol}/{interval} has high < low at {latest.open_time}.",
                            action=AgentAction.RECOMMEND_INVESTIGATION,
                            detail={"symbol": symbol, "interval": interval},
                        )
                    )

        summary = (
            f"Checked {len(symbols)} symbols across {len(intervals)} intervals; "
            f"{len(findings)} finding(s)."
        )
        return self._result(findings, summary)


# ---------------------------------------------------------------------------
# 2. History
# ---------------------------------------------------------------------------


class HistoryAgent(BaseAnalyticsAgent):
    """Reports how much history exists, and where it is too thin to analyze."""

    name = "history"
    description = "Assesses stored history depth and flags periods too thin to analyze."

    def run(self, db: Session, user_id: str, **kwargs: Any) -> AgentResult:
        coverage = repo.data_coverage(db, user_id)
        findings: list[AgentFinding] = []
        required = {
            "external_snapshots": "account snapshots",
            "external_transactions": "transaction history",
            "earn_rewards": "earn reward history",
            "fees": "fee history",
        }
        for key, label in required.items():
            if coverage.get(key, 0) == 0:
                findings.append(
                    AgentFinding(
                        agent=self.name,
                        code=f"missing_{key}",
                        severity=Severity.WARNING,
                        message=f"No {label} stored; metrics that depend on it are marked incomplete.",
                        action=AgentAction.RECOMMEND_INVESTIGATION,
                        detail={"table": key},
                    )
                )
        if coverage.get("external_snapshots", 0) == 1:
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="single_snapshot",
                    severity=Severity.WARNING,
                    message="Only one account snapshot exists, so no change can be measured.",
                    action=AgentAction.RECOMMEND_INVESTIGATION,
                )
            )
        summary = f"Coverage: {coverage}. {len(findings)} finding(s)."
        return self._result(findings, summary)


# ---------------------------------------------------------------------------
# 3. Earnings Analyst
# ---------------------------------------------------------------------------


class EarningsAnalystAgent(BaseAnalyticsAgent):
    """Classifies reward income by product and asset, and flags concentration."""

    name = "earnings_analyst"
    description = "Analyzes Earn rewards by product/asset and flags concentration or gaps."

    def run(self, db: Session, user_id: str, **kwargs: Any) -> AgentResult:
        report = analytics.earnings_report(db, user_id)
        findings: list[AgentFinding] = []
        total = Decimal(report["period_total_usdt"])

        if report["reward_count"] == 0:
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="no_rewards",
                    severity=Severity.INFO,
                    message="No Earn rewards in the period; earnings analytics are empty, not zero.",
                    action=AgentAction.ANALYZE,
                )
            )
        else:
            for entry in report["by_product"]:
                value = Decimal(entry["value_usdt"])
                if total > 0 and value / total > Decimal("0.8"):
                    findings.append(
                        AgentFinding(
                            agent=self.name,
                            code="product_concentration",
                            severity=Severity.INFO,
                            message=(
                                f"{entry['product']} accounts for "
                                f"{(value / total * 100).quantize(Decimal('0.1'))}% of reward income."
                            ),
                            action=AgentAction.CLASSIFY,
                            detail=entry,
                        )
                    )
        if report["metrics_incomplete"]:
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="incomplete_earnings",
                    severity=Severity.WARNING,
                    message=f"Earnings figures are incomplete: {report['incomplete_reason']}",
                    action=AgentAction.RECOMMEND_INVESTIGATION,
                )
            )
        summary = (
            f"Period rewards {report['period_total_usdt']} USDT across "
            f"{len(report['by_product'])} product(s); lifetime {report['lifetime_total_usdt']} USDT."
        )
        return self._result(findings, summary)


# ---------------------------------------------------------------------------
# 4. P&L Analyst
# ---------------------------------------------------------------------------


class PnLAnalystAgent(BaseAnalyticsAgent):
    """Decomposes performance into realized, unrealized, fees and income."""

    name = "pnl_analyst"
    description = "Decomposes portfolio and bot P&L; never reports a derived figure as fact."

    def run(self, db: Session, user_id: str, **kwargs: Any) -> AgentResult:
        portfolio = analytics.portfolio_report(db, user_id)
        bots = analytics.bot_report(db, user_id)
        findings: list[AgentFinding] = []

        if portfolio["realized_pnl"] is None:
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="realized_unknown",
                    severity=Severity.WARNING,
                    message="Realized P&L is not derivable from stored history; it is reported as unknown.",
                    action=AgentAction.RECOMMEND_INVESTIGATION,
                )
            )
        if portfolio["unrealized_pnl"] is None:
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="unrealized_unknown",
                    severity=Severity.WARNING,
                    message="Unrealized P&L needs an opening and closing valuation; one is missing.",
                    action=AgentAction.RECOMMEND_INVESTIGATION,
                )
            )
        for bot in bots["bots"]:
            net = Decimal(bot["net_pnl"])
            if net < 0:
                findings.append(
                    AgentFinding(
                        agent=self.name,
                        code="bot_negative",
                        severity=Severity.INFO,
                        message=f"Bot {bot['bot_ref']} has negative net P&L ({bot['net_pnl']}).",
                        action=AgentAction.CLASSIFY,
                        detail={"bot_ref": bot["bot_ref"], "net_pnl": bot["net_pnl"]},
                    )
                )
        summary = (
            f"Portfolio value {portfolio['total_value']} USDT, net change "
            f"{portfolio['net_change']}, fees {portfolio['fees_paid']}. "
            f"{len(findings)} finding(s)."
        )
        return self._result(findings, summary)


# ---------------------------------------------------------------------------
# 5. Risk Analyst
# ---------------------------------------------------------------------------


class RiskAnalystAgent(BaseAnalyticsAgent):
    """Flags liability, drawdown and concentration risk. Recommends, never acts."""

    name = "risk_analyst"
    description = "Flags margin liability, drawdown and concentration risk."

    def run(self, db: Session, user_id: str, **kwargs: Any) -> AgentResult:
        margin = analytics.margin_report(db, user_id)
        bots = analytics.bot_report(db, user_id)
        portfolio = analytics.portfolio_report(db, user_id)
        findings: list[AgentFinding] = []

        liability = Decimal(margin["total_liability_usdt"])
        if liability > 0:
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="outstanding_liability",
                    severity=Severity.WARNING,
                    message=f"Outstanding margin liability of {margin['total_liability_usdt']} USDT.",
                    action=AgentAction.NOTIFY,
                    detail={"total_liability_usdt": margin["total_liability_usdt"]},
                )
            )
        for entry in margin["liabilities"]:
            level = entry.get("margin_level")
            if level is not None and Decimal(level) < Decimal("1.5"):
                findings.append(
                    AgentFinding(
                        agent=self.name,
                        code="low_margin_level",
                        severity=Severity.CRITICAL,
                        message=f"Margin level {level} on {entry['asset']} is below 1.5.",
                        action=AgentAction.RECOMMEND_INVESTIGATION,
                        detail=entry,
                    )
                )
        for bot in bots["bots"]:
            pct = bot.get("max_drawdown_pct")
            if pct is not None and Decimal(pct) > Decimal("20"):
                findings.append(
                    AgentFinding(
                        agent=self.name,
                        code="high_drawdown",
                        severity=Severity.WARNING,
                        message=f"Bot {bot['bot_ref']} drawdown {pct}% exceeds 20%.",
                        action=AgentAction.NOTIFY,
                        detail={"bot_ref": bot["bot_ref"], "max_drawdown_pct": pct},
                    )
                )
        holdings = portfolio["holdings"]
        total = Decimal(portfolio["total_value"])
        if total > 0 and holdings:
            largest = max(holdings, key=lambda h: Decimal(h["value_usdt"] or "0"))
            share = Decimal(largest["value_usdt"] or "0") / total
            if share > Decimal("0.7"):
                findings.append(
                    AgentFinding(
                        agent=self.name,
                        code="concentration",
                        severity=Severity.INFO,
                        message=(
                            f"{largest['asset']} is {(share * 100).quantize(Decimal('0.1'))}% "
                            "of portfolio value."
                        ),
                        action=AgentAction.CLASSIFY,
                        detail={"asset": largest["asset"], "share": str(share)},
                    )
                )
        summary = f"Liability {margin['total_liability_usdt']} USDT; {len(findings)} risk finding(s)."
        return self._result(findings, summary)


# ---------------------------------------------------------------------------
# 6. Reconciliation
# ---------------------------------------------------------------------------


class ReconciliationAgent(BaseAnalyticsAgent):
    """Runs the reconciliation and classifies any residual."""

    name = "reconciliation"
    description = "Reconciles net change against its components and classifies residuals."

    def run(self, db: Session, user_id: str, **kwargs: Any) -> AgentResult:
        result = analytics.reconcile(db, user_id, persist=kwargs.get("persist", False))
        findings: list[AgentFinding] = []
        status = result["status"]

        if status == "mismatched":
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="unexplained_residual",
                    severity=Severity.CRITICAL,
                    message=(
                        f"Unexplained residual of {result['residual']} USDT exceeds tolerance "
                        f"{result['tolerance']}."
                    ),
                    action=AgentAction.RECOMMEND_INVESTIGATION,
                    detail={"residual": result["residual"]},
                )
            )
        elif status == "incomplete":
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="reconciliation_incomplete",
                    severity=Severity.WARNING,
                    message=f"Reconciliation incomplete: {result['incomplete_reason']}",
                    action=AgentAction.RECOMMEND_INVESTIGATION,
                )
            )
        elif status in ("matched", "within_tolerance"):
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="reconciled",
                    severity=Severity.INFO,
                    message=f"Reconciliation {status} with residual {result['residual']} USDT.",
                    action=AgentAction.CLASSIFY,
                )
            )
        summary = f"Reconciliation status: {status}; residual {result['residual']}."
        return self._result(findings, summary)


# ---------------------------------------------------------------------------
# 7. Audit
# ---------------------------------------------------------------------------


class AuditAgent(BaseAnalyticsAgent):
    """Verifies the read-only guarantee actually held, from the audit trail."""

    name = "audit"
    description = "Verifies no credential was used and no mutating action was recorded."

    def run(self, db: Session, user_id: str, **kwargs: Any) -> AgentResult:
        logs = repo.audit_logs(db, user_id=user_id, limit=500)
        findings: list[AgentFinding] = []

        credential_uses = [log for log in logs if log.credentials_used]
        if credential_uses:
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="credential_used",
                    severity=Severity.CRITICAL,
                    message=f"{len(credential_uses)} audit rows record a credential being used.",
                    action=AgentAction.RECOMMEND_INVESTIGATION,
                    detail={"count": len(credential_uses)},
                )
            )
        mutating = [
            log
            for log in logs
            if any(token in (log.requested_action or "").lower() for token in FORBIDDEN_ACTION_TOKENS)
        ]
        if mutating:
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="mutating_action",
                    severity=Severity.CRITICAL,
                    message=f"{len(mutating)} audit rows record a non-read-only action.",
                    action=AgentAction.RECOMMEND_INVESTIGATION,
                    detail={"count": len(mutating)},
                )
            )
        failures = [log for log in logs if log.outcome == "failure"]
        if failures:
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="integration_failures",
                    severity=Severity.WARNING,
                    message=f"{len(failures)} integration reads failed in the recent window.",
                    action=AgentAction.NOTIFY,
                    detail={"count": len(failures)},
                )
            )
        if not findings:
            findings.append(
                AgentFinding(
                    agent=self.name,
                    code="read_only_verified",
                    severity=Severity.INFO,
                    message=(
                        f"{len(logs)} audit rows reviewed: no credential used, "
                        "no mutating action recorded."
                    ),
                    action=AgentAction.CLASSIFY,
                )
            )
        summary = f"Reviewed {len(logs)} audit rows; {len(findings)} finding(s)."
        return self._result(findings, summary)


# ---------------------------------------------------------------------------
# 8. Reporting
# ---------------------------------------------------------------------------


class ReportingAgent(BaseAnalyticsAgent):
    """Assembles the other agents' findings into one operator-facing summary."""

    name = "reporting"
    description = "Aggregates all analytics agents into a single read-only report."

    def run(self, db: Session, user_id: str, **kwargs: Any) -> AgentResult:
        agents: list[BaseAnalyticsAgent] = [
            MarketDataAgent(),
            HistoryAgent(),
            EarningsAnalystAgent(),
            PnLAnalystAgent(),
            RiskAnalystAgent(),
            ReconciliationAgent(),
            AuditAgent(),
        ]
        findings: list[AgentFinding] = []
        parts: list[str] = []
        for agent in agents:
            try:
                result = agent.run(db, user_id, **kwargs)
            except Exception as exc:  # noqa: BLE001 - one agent must not sink the report
                findings.append(
                    AgentFinding(
                        agent=self.name,
                        code=f"agent_failed:{agent.name}",
                        severity=Severity.WARNING,
                        message=f"{agent.name} could not complete: {exc}",
                        action=AgentAction.RECOMMEND_INVESTIGATION,
                    )
                )
                continue
            findings.extend(result.findings)
            parts.append(f"{agent.name}: {result.summary}")

        critical = sum(1 for f in findings if f.severity is Severity.CRITICAL)
        warning = sum(1 for f in findings if f.severity is Severity.WARNING)
        summary = (
            f"{len(agents)} agents ran; {critical} critical, {warning} warning, "
            f"{len(findings) - critical - warning} informational finding(s)."
        )
        result = self._result(findings, summary)
        result.findings.append(
            AgentFinding(
                agent=self.name,
                code="report_body",
                severity=Severity.INFO,
                message=" | ".join(parts)[:4000],
                action=AgentAction.ANALYZE,
            )
        )
        return result


#: Registry used by the API and the scheduled summary job.
AGENTS: dict[str, type[BaseAnalyticsAgent]] = {
    "market_data": MarketDataAgent,
    "history": HistoryAgent,
    "earnings_analyst": EarningsAnalystAgent,
    "pnl_analyst": PnLAnalystAgent,
    "risk_analyst": RiskAnalystAgent,
    "reconciliation": ReconciliationAgent,
    "audit": AuditAgent,
    "reporting": ReportingAgent,
}


def run_agent(name: str, db: Session, user_id: str, **kwargs: Any) -> AgentResult:
    try:
        cls = AGENTS[name]
    except KeyError as exc:
        raise ValueError(f"unknown analytics agent: {name!r}") from exc
    return cls().run(db, user_id, **kwargs)


def run_all(db: Session, user_id: str, **kwargs: Any) -> dict[str, Any]:
    """Run every agent and return their results keyed by name."""
    out: dict[str, Any] = {}
    for name in AGENTS:
        try:
            out[name] = run_agent(name, db, user_id, **kwargs).to_dict()
        except Exception as exc:  # noqa: BLE001
            out[name] = {"agent": name, "error": str(exc), "read_only": True}
    return out
