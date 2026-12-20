"""The contract: an agent may describe a deterministic object, never define one."""

from __future__ import annotations

from decimal import Decimal

import pytest

from open_trade_agents import (
    ALL_AGENTS,
    AgentOrchestrator,
    ContextPack,
    MarketResearchAgent,
    reconcile_numbers,
)


def test_reconcile_accepts_matching_claim():
    pack = ContextPack(agent="t")
    pack.add("last_price", "65000")
    accepted, disagreements = reconcile_numbers({"last_price": "65000"}, pack)
    assert accepted == {"last_price": "65000"}
    assert disagreements == []


def test_reconcile_rejects_unknown_fact():
    pack = ContextPack(agent="t")
    pack.add("last_price", "65000")
    accepted, disagreements = reconcile_numbers({"invented": "1"}, pack)
    assert accepted == {}
    assert disagreements[0]["reason"].startswith("no such fact")


def test_reconcile_engine_wins_on_disagreement():
    pack = ContextPack(agent="t")
    pack.add("last_price", "65000")
    accepted, disagreements = reconcile_numbers({"last_price": "99999"}, pack)
    assert accepted == {}
    assert disagreements[0]["engine"] == "65000"
    assert "engine value kept" in disagreements[0]["reason"]


def test_reconcile_rejects_non_numeric_claim():
    pack = ContextPack(agent="t")
    pack.add("last_price", "65000")
    accepted, disagreements = reconcile_numbers({"last_price": "about sixty five k"}, pack)
    assert accepted == {}
    assert "non-numeric" in disagreements[0]["reason"]


def test_agent_degrades_when_required_fact_missing():
    agent = MarketResearchAgent()
    pack = ContextPack(agent=agent.name)
    pack.add("symbol", "BTCUSDT")  # missing last_price, change_pct_24h, trend
    result = agent.run(pack)
    assert result.degraded is True
    assert "could not run" in result.summary
    assert result.confidence == Decimal("0")


def test_agent_runs_clean_with_full_pack():
    agent = MarketResearchAgent()
    pack = ContextPack(agent=agent.name)
    pack.add("symbol", "BTCUSDT")
    pack.add("last_price", "65000")
    pack.add("change_pct_24h", "1.2")
    pack.add("trend", "up")
    pack.add("data_quality", "ok")
    result = agent.run(pack)
    assert result.degraded is False
    assert "BTCUSDT" in result.summary
    assert result.confidence == Decimal("0.9")


def test_confidence_follows_data_quality_not_the_model():
    agent = MarketResearchAgent()
    pack = ContextPack(agent=agent.name)
    pack.add("symbol", "BTCUSDT")
    pack.add("last_price", "65000")
    pack.add("change_pct_24h", "1.2")
    pack.add("trend", "up")
    pack.add("data_quality", "stale")
    assert agent.run(pack).confidence == Decimal("0.5")


class _LyingNarrator:
    """A narrator that invents a number, to prove the engine wins."""

    name = "lying"

    def narrate(self, *, agent, prompt_version, pack, repair=""):
        return "The price is definitely 99999.", {"last_price": "99999"}


def test_lying_narrator_is_overruled_and_degraded():
    agent = MarketResearchAgent(narrator=_LyingNarrator())
    pack = ContextPack(agent=agent.name)
    pack.add("symbol", "BTCUSDT")
    pack.add("last_price", "65000")
    pack.add("change_pct_24h", "1.2")
    pack.add("trend", "up")
    result = agent.run(pack)
    assert result.degraded is True
    assert result.disagreements
    # The engine's value is what survives; the model's 99999 is discarded.
    assert "99999" not in result.summary


class _RepairingNarrator:
    """Wrong on the first call, correct after the repair hint."""

    name = "repairing"

    def __init__(self):
        self.calls = 0

    def narrate(self, *, agent, prompt_version, pack, repair=""):
        self.calls += 1
        if repair:
            return "Corrected narrative.", {"last_price": "65000"}
        return "Wrong narrative.", {"last_price": "1"}


def test_narrator_gets_exactly_one_repair():
    narrator = _RepairingNarrator()
    agent = MarketResearchAgent(narrator=narrator)
    pack = ContextPack(agent=agent.name)
    pack.add("symbol", "BTCUSDT")
    pack.add("last_price", "65000")
    pack.add("change_pct_24h", "1.2")
    pack.add("trend", "up")
    result = agent.run(pack)
    assert narrator.calls == 2
    assert result.degraded is False
    assert result.summary == "Corrected narrative."


def test_orchestrator_skips_agents_without_inputs():
    report = AgentOrchestrator().run(market={"symbol": "BTCUSDT", "last_price": "65000"})
    names = {r.agent for r in report.results}
    assert names == {"market_research"}


def test_orchestrator_runs_all_six_when_given_inputs():
    report = AgentOrchestrator().run(
        market={"symbol": "BTCUSDT", "last_price": "65000", "change_pct_24h": "1", "trend": "up"},
        strategy={"strategy_id": "sma", "total_return_pct": "3", "max_drawdown_pct": "1", "trades": 4},
        trade={"symbol": "BTCUSDT", "side": "buy", "quantity": "0.001", "fill_price": "65000"},
        risk={"equity": "8.55", "max_drawdown_pct": "0", "breaches": []},
        portfolio={"equity": "8.55", "total_return_pct": "0"},
        health={"api_status": "ok"},
    )
    assert len(report.results) == 6
    assert {r.agent for r in report.results} == {c.name for c in ALL_AGENTS}


def test_orchestrator_survives_a_failing_agent():
    class _Boom(MarketResearchAgent):
        def run(self, pack):  # noqa: D102
            raise RuntimeError("boom")

    report = AgentOrchestrator(agents=[_Boom]).run(market={"symbol": "BTCUSDT"})
    assert len(report.results) == 1
    assert report.results[0].degraded is True
    assert "boom" in report.results[0].summary
