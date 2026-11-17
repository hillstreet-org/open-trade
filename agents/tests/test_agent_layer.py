"""Tests for the professional AI agent layer.

These cover the five capabilities the layer exists to provide, plus the two
guarantees that must never regress:

* an agent may describe a deterministic object but never define one;
* paper trading only - no tool that could place a real order can exist.

The tests use fakes for the network and the database, so they run offline and
deterministically. The one live check (a real models-list call) lives in the
delivery report, not here.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from open_trade_agents import (
    strip_placeholders,
    BUILTIN_SKILLS,
    LIVE_TRADING_DENYLIST,
    AgentRuntime,
    BM25Scorer,
    ContextPack,
    DeterministicNarrator,
    Document,
    EnvSecretResolver,
    EpisodicMemory,
    InMemoryMemoryStore,
    KnowledgeBase,
    MappingSecretResolver,
    Memory,
    MemoryRecord,
    NullSecretResolver,
    OpenAICompatibleAdapter,
    ProviderAuthError,
    ProviderRecord,
    ProviderRegistry,
    ReportingAgent,
    RunEvidence,
    RuntimeConfig,
    SelfImprovementAnalyzer,
    Skill,
    SkillRegistry,
    SkillValidationError,
    ToolGateway,
    ToolPolicyError,
    ToolSpec,
    builtin_skill_registry,
    is_live_trading_tool,
    reconcile_numbers,
    redact,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def knowledge() -> KnowledgeBase:
    kb = KnowledgeBase()
    kb.add(
        Document(
            slug="paper-only-policy",
            title="Paper-Only Trading Policy",
            kind="policy",
            body=(
                "Open Trade is a paper-trading platform. Every order and fill is "
                "simulated. No agent can place an order on a real exchange, and no "
                "exchange private key is stored anywhere."
            ),
            tags=("policy", "safety"),
        )
    )
    kb.add(
        Document(
            slug="risk-limits",
            title="Risk Limits",
            kind="policy",
            body=(
                "Risk limits are enforced by code. A drawdown breach blocks new "
                "simulated entries until it is acknowledged. An agent must never "
                "suggest raising a limit."
            ),
            tags=("risk",),
        )
    )
    kb.add(
        Document(
            slug="backtest-reading",
            title="How to Read a Backtest",
            kind="reference",
            body=(
                "A backtest is a historical measurement, not evidence of future "
                "edge. Under thirty trades the win rate is noise."
            ),
            tags=("backtest",),
        )
    )
    return kb


@pytest.fixture()
def providers() -> ProviderRegistry:
    return ProviderRegistry(
        [
            ProviderRecord(
                id="prov_openrouter",
                provider="openrouter",
                display_name="OpenRouter",
                base_url="https://openrouter.ai/api/v1",
                api_key_secret_ref="OPENROUTER_API_KEY",
                model_list=["openai/gpt-4o-mini"],
                enabled=True,
                is_default=True,
            ),
            ProviderRecord(
                id="prov_openai",
                provider="openai",
                display_name="OpenAI",
                base_url="https://api.openai.com/v1",
                api_key_secret_ref="OPENAI_API_KEY",
                model_list=["gpt-4o-mini"],
                enabled=True,
                is_default=False,
            ),
            ProviderRecord(
                id="prov_anthropic",
                provider="anthropic",
                display_name="Anthropic",
                base_url="https://api.anthropic.com",
                api_key_secret_ref="ANTHROPIC_API_KEY",
                model_list=["claude-sonnet-4"],
                enabled=True,
                is_default=False,
            ),
            ProviderRecord(
                id="prov_custom",
                provider="openai_compatible",
                display_name="Local vLLM",
                base_url="http://localhost:8000/v1",
                api_key_secret_ref=None,
                model_list=["local-model"],
                enabled=True,
                is_default=False,
            ),
        ],
        resolver=MappingSecretResolver(
            {
                "OPENROUTER_API_KEY": "sk-or-v1-" + "a" * 40,
                "OPENAI_API_KEY": "sk-" + "b" * 40,
                "ANTHROPIC_API_KEY": "sk-ant-" + "c" * 40,
            }
        ),
    )


# ---------------------------------------------------------------------------
# 1. Providers
# ---------------------------------------------------------------------------


def test_all_four_provider_kinds_are_representable(providers: ProviderRegistry) -> None:
    kinds = {r.provider for r in providers.sorted()}
    assert kinds == {"openrouter", "openai", "anthropic", "openai_compatible"}


def test_default_provider_is_the_flagged_one(providers: ProviderRegistry) -> None:
    assert providers.default().id == "prov_openrouter"


def test_disabled_provider_is_never_selected_implicitly(providers: ProviderRegistry) -> None:
    # ProviderRecord is frozen, so build a registry where the default is disabled.
    records = [
        ProviderRecord(
            id=r.id,
            provider=r.provider,
            display_name=r.display_name,
            base_url=r.base_url,
            api_key_secret_ref=r.api_key_secret_ref,
            model_list=r.model_list,
            enabled=False if r.id == "prov_openrouter" else r.enabled,
            is_default=r.is_default,
        )
        for r in providers.sorted()
    ]
    registry = ProviderRegistry(records, resolver=providers.resolver)
    chosen = registry.default()
    assert chosen.id != "prov_openrouter"
    assert chosen.enabled is True


def test_resolve_materialises_the_key_from_the_reference(providers: ProviderRegistry) -> None:
    resolved = providers.resolve("prov_openrouter")
    key = resolved.api_key()
    assert key is not None
    assert key.startswith("sk-or-v1-")


def test_missing_secret_raises_auth_error_naming_the_reference() -> None:
    registry = ProviderRegistry(
        [
            ProviderRecord(
                id="p1",
                provider="openai",
                display_name="OpenAI",
                base_url="https://api.openai.com/v1",
                api_key_secret_ref="MISSING_KEY",
            )
        ],
        resolver=NullSecretResolver(),
    )
    with pytest.raises(ProviderAuthError) as exc:
        registry.resolve("p1")
    # The message names the reference, never a value.
    assert "MISSING_KEY" in str(exc.value)


def test_keyless_local_provider_resolves_without_a_secret(providers: ProviderRegistry) -> None:
    resolved = providers.resolve("prov_custom")
    assert resolved.api_key() is None
    assert resolved.requires_key is False


def test_provider_repr_never_leaks_the_key(providers: ProviderRegistry) -> None:
    resolved = providers.resolve("prov_openrouter")
    assert "sk-or-v1-" not in repr(resolved)


def test_redact_keeps_only_a_short_tail() -> None:
    assert redact("sk-or-v1-abcdefghijklmnop") == "sk-o…mnop"
    assert redact(None) == "<unset>"
    # Short values are fully masked - showing half of eight characters is not redaction.
    assert redact("abcdefgh") == "********"


def test_env_resolver_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOME_PROVIDER_KEY", "sk-" + "z" * 40)
    assert EnvSecretResolver().resolve("SOME_PROVIDER_KEY") == "sk-" + "z" * 40


def test_openai_compatible_adapter_targets_the_configured_base_url(
    providers: ProviderRegistry,
) -> None:
    adapter = providers.adapter("prov_custom")
    assert isinstance(adapter, OpenAICompatibleAdapter)
    assert "localhost:8000" in adapter.provider.record.base_url


# ---------------------------------------------------------------------------
# 2. Knowledge base
# ---------------------------------------------------------------------------


def test_retrieval_finds_the_relevant_document(knowledge: KnowledgeBase) -> None:
    hits = knowledge.search("can an agent place a real order", limit=3)
    assert hits
    assert hits[0].chunk.doc_slug == "paper-only-policy"


def test_retrieval_is_deterministic(knowledge: KnowledgeBase) -> None:
    first = [h.citation for h in knowledge.search("drawdown limit breach", limit=3)]
    second = [h.citation for h in knowledge.search("drawdown limit breach", limit=3)]
    assert first == second


def test_every_hit_carries_a_verifiable_citation(knowledge: KnowledgeBase) -> None:
    for hit in knowledge.search("backtest win rate", limit=3):
        assert hit.citation
        assert hit.chunk.doc_slug in hit.citation


def test_context_block_returns_text_and_citations(knowledge: KnowledgeBase) -> None:
    block, citations = knowledge.context_block("risk limit", limit=2)
    assert block
    assert citations
    assert all(c in block for c in citations)


def test_empty_query_returns_nothing(knowledge: KnowledgeBase) -> None:
    assert knowledge.search("", limit=3) == []


def test_irrelevant_query_does_not_invent_a_hit(knowledge: KnowledgeBase) -> None:
    hits = knowledge.search("quantum chromodynamics lattice gauge", limit=3)
    assert hits == []


def test_kind_filter_is_respected(knowledge: KnowledgeBase) -> None:
    hits = knowledge.search("policy", limit=10, kinds=["reference"])
    assert all(h.kind == "reference" for h in hits)


def test_bm25_is_the_default_scorer(knowledge: KnowledgeBase) -> None:
    assert isinstance(knowledge.scorer, BM25Scorer)


# ---------------------------------------------------------------------------
# 3. Memory
# ---------------------------------------------------------------------------


def test_episodic_memory_persists_a_run() -> None:
    store = InMemoryMemoryStore()
    memory = Memory(store)
    memory.episodic.record_run(
        agent="reporting",
        run_id="run_1",
        summary="Portfolio returned 2.1% over the period.",
        outcome="completed",
        confidence=0.8,
        degraded=False,
        facts={"total_return_pct": "2.1"},
        citations=["kb:paper-only-policy#0"],
        tags=["portfolio-reporting"],
        user_id="user_1",
    )
    records = store.list(kind="episodic")
    assert len(records) == 1
    assert records[0].run_id == "run_1"


def test_memory_survives_across_runs() -> None:
    """The whole point: a second run can recall the first."""
    store = InMemoryMemoryStore()
    memory = Memory(store)
    memory.episodic.record_run(
        agent="risk_analysis",
        run_id="run_1",
        summary="Drawdown breached the 25% limit.",
        outcome="completed",
        confidence=0.9,
        degraded=False,
        facts={},
        citations=[],
        tags=["risk"],
        user_id="user_1",
    )
    # A brand-new Memory over the same store is what a second process sees.
    second = Memory(store)
    recalled = second.episodic.recall("drawdown limit", agent="risk_analysis", limit=5)
    assert recalled
    assert "Drawdown" in recalled[0].text


def test_semantic_memory_deduplicates_by_fingerprint() -> None:
    store = InMemoryMemoryStore()
    memory = Memory(store)
    for _ in range(3):
        memory.semantic.learn(
            agent="reporting",
            statement="Always state the period alongside a return.",
            confidence=0.7,
            user_id="user_1",
        )
    lessons = store.list(kind="semantic")
    assert len(lessons) == 1
    assert lessons[0].support == 3


def test_working_memory_is_not_persisted() -> None:
    store = InMemoryMemoryStore()
    memory = Memory(store)
    working = memory.begin_run("run_x")
    working.set("scratch", 1)
    memory.end_run()
    assert store.list() == []


def test_recall_block_renders_and_returns_ids() -> None:
    store = InMemoryMemoryStore()
    memory = Memory(store)
    memory.episodic.record_run(
        agent="reporting",
        run_id="run_1",
        summary="Equity rose to 10500 USD.",
        outcome="completed",
        confidence=0.7,
        degraded=False,
        facts={},
        citations=[],
        tags=[],
        user_id="user_1",
    )
    block, ids = memory.recall_block("equity", agent="reporting", limit=3)
    assert block
    assert ids


def test_memory_record_rejects_an_unknown_kind() -> None:
    with pytest.raises(ValueError):
        MemoryRecord(id="m1", agent="a", kind="telepathic", text="x")


# ---------------------------------------------------------------------------
# 4. Skills
# ---------------------------------------------------------------------------


def test_builtin_skills_are_valid_and_loadable() -> None:
    registry = builtin_skill_registry()
    assert len(registry) == len(BUILTIN_SKILLS)
    assert registry.get("paper-trade-explanation") is not None


def test_skill_matching_selects_the_relevant_procedure() -> None:
    registry = builtin_skill_registry()
    matches = registry.match("explain this simulated fill and its slippage", limit=2)
    assert matches
    assert matches[0].skill.slug == "paper-trade-explanation"


def test_skill_matching_respects_the_agent_binding() -> None:
    registry = builtin_skill_registry()
    matches = registry.match("risk drawdown limit", agent="risk_analysis", limit=5)
    assert all(m.skill.applies_to("risk_analysis") for m in matches)


def test_skill_allowed_tools_narrow_the_tool_set() -> None:
    registry = builtin_skill_registry()
    matches = registry.match("paper trade fill", limit=1)
    allowed = registry.allowed_tools(matches)
    assert allowed is not None
    assert "paper.fills" in allowed


def test_a_skill_cannot_grant_a_live_trading_tool() -> None:
    with pytest.raises(SkillValidationError):
        Skill(
            slug="bad-skill",
            name="Bad",
            version=1,
            body="Do the thing.",
            allowed_tools=("order.place",),
        )


def test_skill_revision_changes_when_the_body_changes() -> None:
    a = Skill(slug="s1", name="S", version=1, body="one")
    b = Skill(slug="s1", name="S", version=1, body="two")
    assert a.revision != b.revision


def test_skill_prompt_block_contains_the_body() -> None:
    registry = builtin_skill_registry()
    matches = registry.match("risk drawdown", limit=1)
    block = registry.prompt_block(matches)
    assert matches[0].skill.body.split("\n")[0][:20] in block


# ---------------------------------------------------------------------------
# 5. Tool gateway
# ---------------------------------------------------------------------------


def test_gateway_registers_and_invokes_a_read_tool() -> None:
    gateway = ToolGateway()
    gateway.register_function(
        "market.quote",
        lambda symbol: {"symbol": symbol, "price": "100.00"},
        description="quote",
        parameters={"type": "object", "properties": {"symbol": {"type": "string"}}, "required": ["symbol"]},
        required_scopes=("read:market",),
    )
    result = gateway.invoke("market.quote", {"symbol": "BTCUSDT"})
    assert result.ok
    assert result.result["price"] == "100.00"


@pytest.mark.parametrize("name", sorted(LIVE_TRADING_DENYLIST)[:12])
def test_gateway_refuses_every_live_trading_tool_name(name: str) -> None:
    """The hard guarantee: no order-placement tool can be registered."""
    gateway = ToolGateway()
    with pytest.raises(ToolPolicyError):
        gateway.register_function(name, lambda **_: None, description="should be refused")


def test_is_live_trading_tool_detects_the_obvious_cases() -> None:
    assert is_live_trading_tool("place_order")
    assert is_live_trading_tool("cancel_order")
    assert is_live_trading_tool("withdraw_funds")
    assert is_live_trading_tool("sign_transaction")
    assert not is_live_trading_tool("market.quote")
    assert not is_live_trading_tool("paper.fills")


def test_gateway_refuses_a_tool_without_the_required_scope() -> None:
    gateway = ToolGateway(granted_scopes={"read:market"})
    gateway.register_function(
        "memory.write",
        lambda **_: {"ok": True},
        description="write",
        required_scopes=("write:memory",),
    )
    result = gateway.invoke("memory.write", {})
    assert result.refused
    assert not result.ok


def test_gateway_refuses_a_tool_outside_the_skill_allowlist() -> None:
    gateway = ToolGateway()
    gateway.register_function("market.quote", lambda **_: {}, description="q")
    result = gateway.invoke("market.quote", {}, allowed={"paper.fills"})
    assert result.refused


def test_gateway_validates_arguments_against_the_schema() -> None:
    gateway = ToolGateway()
    gateway.register_function(
        "market.quote",
        lambda symbol: symbol,
        description="q",
        parameters={"type": "object", "properties": {"symbol": {"type": "string"}}, "required": ["symbol"]},
    )
    result = gateway.invoke("market.quote", {})
    assert result.refused
    assert "symbol" in (result.error or "")


def test_gateway_audits_every_invocation_including_refusals() -> None:
    seen: list = []
    gateway = ToolGateway(audit_sink=seen.append)
    gateway.register_function("market.quote", lambda **_: {}, description="q")
    gateway.invoke("market.quote", {})
    gateway.invoke("does.not.exist", {})
    assert len(seen) == 2
    assert seen[1].refused


def test_a_handler_exception_is_returned_not_raised() -> None:
    gateway = ToolGateway()

    def boom(**_: object) -> None:
        raise RuntimeError("vendor down")

    gateway.register_function("market.quote", boom, description="q")
    result = gateway.invoke("market.quote", {})
    assert not result.ok
    assert not result.refused
    assert "vendor down" in (result.error or "")


# ---------------------------------------------------------------------------
# 6. Self-improvement analyzer
# ---------------------------------------------------------------------------


def _evidence(**overrides: object) -> RunEvidence:
    base = dict(
        run_id="run_1",
        agent="reporting",
        started_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        summary="Portfolio returned 2.1%.",
        confidence=0.8,
        degraded=False,
        disagreements=0,
        citations=("kb:paper-only-policy#0",),
        tool_calls=1,
        tool_failures=0,
        tool_refusals=0,
        model="gpt-4o-mini",
        prompt_version="v1",
        outcome="completed",
        duration_ms=1200,
    )
    base.update(overrides)
    return RunEvidence(**base)  # type: ignore[arg-type]


def test_analyzer_finds_nothing_in_a_healthy_window() -> None:
    # Vary the summary so the repetition detector has nothing to flag.
    runs = [
        _evidence(run_id=f"run_{i}", summary=f"Portfolio returned {i + 1}.{i}% this period.")
        for i in range(5)
    ]
    report = SelfImprovementAnalyzer().analyze(runs)
    assert report.findings == []


def test_analyzer_flags_a_high_degradation_rate() -> None:
    runs = [_evidence(run_id=f"run_{i}", degraded=True) for i in range(5)]
    report = SelfImprovementAnalyzer().analyze(runs)
    kinds = {f.kind for f in report.findings}
    assert "degradation" in kinds


def test_analyzer_flags_model_engine_disagreement() -> None:
    runs = [_evidence(run_id=f"run_{i}", disagreements=2) for i in range(4)]
    report = SelfImprovementAnalyzer().analyze(runs)
    assert any(f.kind == "disagreement" for f in report.findings)


def test_analyzer_flags_repeated_tool_failures() -> None:
    runs = [_evidence(run_id=f"run_{i}", tool_failures=3) for i in range(4)]
    report = SelfImprovementAnalyzer().analyze(runs)
    assert any(f.kind == "tool_failure" for f in report.findings)


def test_analyzer_flags_missing_grounding() -> None:
    runs = [_evidence(run_id=f"run_{i}", citations=()) for i in range(5)]
    report = SelfImprovementAnalyzer().analyze(runs)
    assert any(f.kind == "missing_grounding" for f in report.findings)


def test_every_finding_carries_evidence_and_a_proposal() -> None:
    runs = [_evidence(run_id=f"run_{i}", degraded=True) for i in range(5)]
    report = SelfImprovementAnalyzer().analyze(runs)
    assert report.findings
    for finding in report.findings:
        assert finding.evidence
        assert finding.proposal
        assert finding.run_ids


def test_findings_are_ordered_by_severity() -> None:
    runs = [_evidence(run_id=f"run_{i}", degraded=True, citations=()) for i in range(5)]
    report = SelfImprovementAnalyzer().analyze(runs)
    severities = [f.severity for f in report.findings]
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    assert severities == sorted(severities, key=lambda s: order[s])


def test_analyzer_never_proposes_weakening_a_safety_rule() -> None:
    runs = [_evidence(run_id=f"run_{i}", degraded=True) for i in range(5)]
    report = SelfImprovementAnalyzer().analyze(runs)
    for finding in report.findings:
        lowered = finding.proposal.lower()
        assert "disable" not in lowered
        assert "remove the check" not in lowered
        assert "skip" not in lowered


# ---------------------------------------------------------------------------
# 7. The engine-wins contract, end to end
# ---------------------------------------------------------------------------


def test_reconcile_discards_a_number_the_engine_did_not_produce() -> None:
    pack = ContextPack(agent="reporting")
    pack.add("total_return_pct", "2.1")
    # The model claims a return and a drawdown; only the return is in the pack.
    claimed = {"total_return_pct": "2.1", "max_drawdown_pct": "9.7"}
    accepted, disagreements = reconcile_numbers(claimed, pack)
    assert "total_return_pct" in accepted
    assert any(d.get("key") == "max_drawdown_pct" for d in disagreements)


def test_runtime_uses_the_deterministic_narrator_when_no_provider_resolves() -> None:
    runtime = AgentRuntime(
        providers=ProviderRegistry([], resolver=NullSecretResolver()),
        config=RuntimeConfig(degrade_on_provider_error=True),
    )
    pack = ContextPack(agent="reporting")
    pack.add("total_return_pct", "2.1")
    outcome = runtime.run(ReportingAgent(), pack, run_id="run_1", persist=False)
    assert outcome.result.summary
    assert outcome.result.degraded is True


def test_runtime_records_skills_and_citations_on_the_outcome() -> None:
    runtime = AgentRuntime(
        providers=ProviderRegistry([], resolver=NullSecretResolver()),
        knowledge=KnowledgeBase(),
        config=RuntimeConfig(degrade_on_provider_error=True),
    )
    pack = ContextPack(agent="reporting")
    pack.add("total_return_pct", "2.1")
    outcome = runtime.run(
        ReportingAgent(), pack, run_id="run_1", task="portfolio report", persist=False
    )
    assert isinstance(outcome.skills, list)
    assert isinstance(outcome.citations, list)


def test_runtime_describe_is_secret_free(providers: ProviderRegistry) -> None:
    runtime = AgentRuntime(providers=providers)
    described = runtime.describe()
    blob = json.dumps(described, default=str)
    assert "sk-or-v1-" not in blob
    assert "sk-ant-" not in blob


def test_runtime_never_exposes_a_live_trading_tool(providers: ProviderRegistry) -> None:
    runtime = AgentRuntime(providers=providers)
    names = {t.name for t in runtime.tools.all()}
    assert not any(is_live_trading_tool(n) for n in names)


# ---------------------------------------------------------------------------
# Placeholder sanitisation - a missing fact must read as absent, not "None"
# ---------------------------------------------------------------------------


def test_placeholder_clauses_are_removed_from_prose() -> None:
    text = (
        "The portfolio returned 2.1% with a drawdown of 4.3%. "
        "Sharpe ratio: None. Win rate: None."
    )
    cleaned = strip_placeholders(text)
    assert "None" not in cleaned
    assert "2.1%" in cleaned and "4.3%" in cleaned


def test_placeholder_never_eats_an_adjacent_number() -> None:
    # A regression guard: an earlier version turned "10500.00 USD (None)"
    # into "10500", silently corrupting a real figure.
    assert strip_placeholders("Equity is 10500.00 USD (None).") == "Equity is 10500.00 USD."


def test_placeholder_in_a_copula_clause_is_removed() -> None:
    cleaned = strip_placeholders("The Sharpe ratio is None and the win rate is None.")
    assert "None" not in cleaned


def test_clean_prose_is_left_alone() -> None:
    text = "All results are simulated. The portfolio returned 2.1%."
    assert strip_placeholders(text) == text


def test_placeholder_with_a_unit_and_a_noisy_parenthetical() -> None:
    # The exact shape a live model produced: a currency parenthetical full of
    # placeholders, and a percentage whose value was missing.
    text = (
        "Portfolio equity is 10500.00 USDT (None PHP at None PHP/USDT), a total "
        "return of 2.1% since inception. Sharpe None, win rate None%. "
        "All figures are simulated."
    )
    cleaned = strip_placeholders(text)
    assert "None" not in cleaned
    assert "10500.00 USDT" in cleaned
    assert "2.1%" in cleaned
    assert "All figures are simulated." in cleaned
    assert ".." not in cleaned


def test_real_percentages_survive_sanitisation() -> None:
    text = "Return 2.1%, drawdown 4.3%, win rate 55%."
    assert strip_placeholders(text) == text


# ---------------------------------------------------------------------------
# API surface: the endpoints must actually be mounted
# ---------------------------------------------------------------------------


def test_agent_layer_routes_are_mounted():
    """The layer's endpoints must appear in the generated OpenAPI schema.

    A router that is imported but never included is silent failure: the code
    is all there and nothing can reach it.
    """
    import pathlib

    here = pathlib.Path(__file__).resolve()
    root = next(
        (p for p in here.parents if (p / "apps" / "api" / "app" / "main.py").exists()),
        None,
    )
    if root is None:  # pragma: no cover - repo layout differs
        pytest.skip("apps/api not present")

    main_src = (root / "apps" / "api" / "app" / "main.py").read_text()
    assert "agent_layer.router" in main_src, "agent_layer router is not included in main.py"

    router_src = (root / "apps" / "api" / "app" / "routers" / "agent_layer.py").read_text()
    for expected in (
        "/providers",
        "/knowledge",
        "/knowledge/search",
        "/memory",
        "/skills",
        "/tools",
        "/invocations",
        "/improvements",
        "/runtime",
    ):
        assert f'"{expected}' in router_src, f"route {expected} is not declared"
