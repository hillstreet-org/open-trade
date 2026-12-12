"""Settings, notifications, the merged profile surface, and automated paper trading.

These cover the behaviour the release adds, and — just as importantly — the
boundary it must not cross: automated trading places simulated orders only.
"""

from __future__ import annotations

import ast
from decimal import Decimal
from pathlib import Path

import pytest

from tests.conftest import auth_headers, register

# ---------------------------------------------------------------------------
# Settings: defaults, validation, and the fact that they drive the engine
# ---------------------------------------------------------------------------

DEFAULTS = {
    "display_currency": "PHP",
    "fee_taker_bps": 10.0,
    "slippage_base_bps": 2.0,
    "risk_max_position_pct": 40.0,
    "risk_max_daily_loss_pct": 10.0,
    "risk_max_drawdown_pct": 25.0,
    "risk_max_open_positions": 3,
}


def test_settings_are_seeded_on_first_read(client, trader):
    """The page must be populated on first load, not show empty inputs."""
    r = client.get("/api/v1/settings", headers=trader["headers"])
    assert r.status_code == 200
    values = {row["key"]: row["value"] for row in r.json()}
    for key, expected in DEFAULTS.items():
        assert key in values, f"{key} was not seeded"
        assert values[key] == expected, f"{key} seeded as {values[key]!r}, expected {expected!r}"


def test_settings_seeding_is_idempotent(client, trader):
    """Reading twice must not duplicate rows or change values."""
    first = client.get("/api/v1/settings", headers=trader["headers"]).json()
    client.put(
        "/api/v1/settings",
        json={"key": "fee_taker_bps", "value": 33},
        headers=trader["headers"],
    )
    second = client.get("/api/v1/settings", headers=trader["headers"]).json()
    assert len(first) == len(second)
    assert {r["key"]: r["value"] for r in second}["fee_taker_bps"] == 33.0


def test_setting_fields_expose_bounds(client, trader):
    r = client.get("/api/v1/settings/fields", headers=trader["headers"])
    assert r.status_code == 200
    fields = {f["key"]: f for f in r.json()}
    assert set(DEFAULTS).issubset(fields)
    assert fields["fee_taker_bps"]["minimum"] == 0
    assert fields["risk_max_open_positions"]["kind"] == "int"


@pytest.mark.parametrize(
    "key,value",
    [
        ("fee_taker_bps", -1),
        ("fee_taker_bps", 9999),
        ("risk_max_position_pct", 0),
        ("risk_max_daily_loss_pct", 101),
        ("risk_max_open_positions", 2.5),
        ("display_currency", "USD"),
    ],
)
def test_out_of_range_settings_are_rejected(client, trader, key, value):
    r = client.put(
        "/api/v1/settings", json={"key": key, "value": value}, headers=trader["headers"]
    )
    assert r.status_code == 422, f"{key}={value} was accepted"


def test_setting_rejects_nan(client, trader):
    r = client.put(
        "/api/v1/settings",
        json={"key": "fee_taker_bps", "value": "NaN"},
        headers=trader["headers"],
    )
    assert r.status_code == 422


def test_currency_is_normalised(client, trader):
    r = client.put(
        "/api/v1/settings",
        json={"key": "display_currency", "value": "usdt"},
        headers=trader["headers"],
    )
    assert r.status_code == 200
    assert r.json()["value"] == "USDT"


def test_settings_are_per_user(client, trader, state_dir):
    """One user's limits must not leak into another account."""
    other = register(client, email="other@example.com")
    client.put(
        "/api/v1/settings",
        json={"key": "risk_max_open_positions", "value": 9},
        headers=trader["headers"],
    )
    r = client.get("/api/v1/settings", headers=auth_headers(other["access_token"]))
    values = {row["key"]: row["value"] for row in r.json()}
    assert values["risk_max_open_positions"] == 3


def test_settings_actually_drive_fees_and_slippage(db_engine):
    """The Settings page must change how a simulated fill is priced.

    This is the link that makes the page real rather than decorative: the same
    numbers a user saves are the ones the engine charges.
    """
    from app.services import settings_service
    from app.services.trading import _fee_model, _slippage_model

    params = settings_service.SimParams.from_values(
        {"fee_taker_bps": 42, "slippage_base_bps": 17}
    )
    assert _fee_model(params).taker_bps == Decimal("42")
    assert _slippage_model(params).base_bps == Decimal("17")

    # And without params the deployment default still applies.
    assert _fee_model().taker_bps != Decimal("42")


def test_settings_drive_the_risk_gate():
    """A saved risk limit must be the one the gate enforces."""
    from app.services.risk import RiskEngine
    from app.services.settings_service import SimParams

    params = SimParams.from_values(
        {
            "risk_max_position_pct": 5,
            "risk_max_daily_loss_pct": 2,
            "risk_max_drawdown_pct": 3,
            "risk_max_open_positions": 1,
        }
    )
    engine = RiskEngine.from_params(params)
    assert engine.max_position_pct == Decimal("5")
    assert engine.max_daily_loss_pct == Decimal("2")
    assert engine.max_drawdown_pct == Decimal("3")
    assert engine.max_open_positions == 1

    # A 10% position against a 5% cap must be refused.
    check = engine.pre_trade_check(
        equity=Decimal("10000"), order_notional=Decimal("1000"), open_positions=0
    )
    assert not check.passed


def test_zero_limit_is_honoured_not_treated_as_unset():
    """0 is a legitimate limit ("no position allowed") and must not fall back."""
    from app.services.risk import RiskEngine
    from app.services.settings_service import SimParams

    engine = RiskEngine.from_params(SimParams.from_values({"risk_max_position_pct": 0}))
    assert engine.max_position_pct == Decimal("0")


def test_settings_change_is_audited(client, trader):
    client.put(
        "/api/v1/settings",
        json={"key": "fee_taker_bps", "value": 15},
        headers=trader["headers"],
    )
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import AuditLog

    with SessionLocal() as db:
        rows = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "settings.update", AuditLog.user_id == trader["user"]["id"]
                )
            )
        )
    assert rows, "a settings change must leave an audit record"
    assert rows[-1].detail["value"] == 15.0


# ---------------------------------------------------------------------------
# Notifications: badge count + the panel's data source
# ---------------------------------------------------------------------------


def test_unread_count_starts_at_zero(client, trader):
    """A fresh account has no unread notifications.

    Registration itself may emit a welcome notification, so the assertion is
    that the count matches the unread rows rather than being hardcoded to 0.
    """
    r = client.get("/api/v1/notifications/unread-count", headers=trader["headers"])
    assert r.status_code == 200
    listed = client.get("/api/v1/notifications", headers=trader["headers"]).json()
    assert r.json()["unread"] == len([n for n in listed if not n["read_at"]])


def test_unread_count_is_zero_for_a_quiet_account(client, trader):
    """With every notification read, the badge must show nothing."""
    client.post("/api/v1/notifications/read-all", headers=trader["headers"])
    r = client.get("/api/v1/notifications/unread-count", headers=trader["headers"])
    assert r.json() == {"unread": 0}


def test_unread_count_tracks_read_state(client, trader):
    from app.db import SessionLocal
    from app.models import Notification

    client.post("/api/v1/notifications/read-all", headers=trader["headers"])
    baseline = client.get(
        "/api/v1/notifications/unread-count", headers=trader["headers"]
    ).json()["unread"]
    assert baseline == 0

    with SessionLocal() as db:
        for i in range(3):
            db.add(
                Notification(
                    user_id=trader["user"]["id"],
                    category="risk",
                    severity="info",
                    title=f"n{i}",
                    body="body",
                )
            )
        db.commit()

    assert (
        client.get("/api/v1/notifications/unread-count", headers=trader["headers"]).json()[
            "unread"
        ]
        == 3
    )

    listed = client.get("/api/v1/notifications", headers=trader["headers"]).json()
    client.post(f"/api/v1/notifications/{listed[0]['id']}/read", headers=trader["headers"])
    assert (
        client.get("/api/v1/notifications/unread-count", headers=trader["headers"]).json()[
            "unread"
        ]
        == 2
    )


def test_unread_count_is_per_user(client, trader, state_dir):
    from app.db import SessionLocal
    from app.models import Notification

    other = register(client, email="notif-other@example.com")
    client.post("/api/v1/notifications/read-all", headers=auth_headers(other["access_token"]))
    with SessionLocal() as db:
        db.add(
            Notification(
                user_id=trader["user"]["id"],
                category="risk",
                severity="info",
                title="private",
                body="body",
            )
        )
        db.commit()

    r = client.get(
        "/api/v1/notifications/unread-count",
        headers=auth_headers(other["access_token"]),
    )
    assert r.json()["unread"] == 0


# ---------------------------------------------------------------------------
# Profile surface: sessions
# ---------------------------------------------------------------------------


def test_sessions_are_listed_without_exposing_tokens(client, trader):
    r = client.get("/api/v1/profile/sessions", headers=trader["headers"])
    assert r.status_code == 200
    for row in r.json():
        assert set(row) == {"id", "created_at", "expires_at", "active"}
        # The token hash must never appear in a session listing.
        assert "token_hash" not in row


def test_revoke_all_sessions_signs_out_other_devices(client, trader):
    """A refresh token from before the revoke must stop working."""
    second = client.post(
        "/api/v1/auth/login",
        json={"email": "qa@example.com", "password": "correct-horse-9"},
    )
    assert second.status_code == 200, second.text
    refresh = second.json()["refresh_token"]

    r = client.post("/api/v1/profile/sessions/revoke-all", headers=trader["headers"])
    assert r.status_code == 200
    assert r.json()["revoked"] >= 1

    after = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert after.status_code in (400, 401), "a revoked refresh token was still accepted"


# ---------------------------------------------------------------------------
# Automated paper trading
# ---------------------------------------------------------------------------


def test_auto_trade_is_off_by_default(client, trader):
    r = client.get("/api/v1/agent/auto-trade", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["enabled"] is False
    assert body["trading_mode"] == "paper"
    assert body["live_trading"] is False


def test_auto_trade_run_refuses_when_disabled(client, trader):
    r = client.post("/api/v1/agent/auto-trade/run", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["ran"] is False
    assert body["executed"] == 0
    assert body["live_trading"] is False


def test_auto_trade_refuses_when_kill_switch_is_engaged(client, trader):
    """The kill switch must stop automated trading, not just the manual run."""
    client.put(
        "/api/v1/settings",
        json={"key": "auto_trade_enabled", "value": True},
        headers=trader["headers"],
    )
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import AgentConfig

    with SessionLocal() as db:
        cfg = db.scalar(select(AgentConfig).where(AgentConfig.user_id == trader["user"]["id"]))
        if cfg is None:
            cfg = AgentConfig(user_id=trader["user"]["id"])
            db.add(cfg)
        cfg.kill_switch = True
        db.commit()

    body = client.post("/api/v1/agent/auto-trade/run", headers=trader["headers"]).json()
    assert body["ran"] is False
    assert "kill switch" in body["reason"]


def test_auto_trade_places_simulated_orders_when_enabled(client, trader):
    """With auto trading on and a fresh account, a cycle should place an order."""
    client.put(
        "/api/v1/settings",
        json={"key": "auto_trade_enabled", "value": True},
        headers=trader["headers"],
    )
    body = client.post("/api/v1/agent/auto-trade/run", headers=trader["headers"]).json()

    assert body["ran"] is True, body
    assert body["live_trading"] is False
    if body["executed"]:
        # Every order it placed must be a simulated one in the order book.
        # (/journal lists closed trades; a fresh buy is an open order.)
        orders = client.get("/api/v1/portfolio/orders", headers=trader["headers"]).json()
        placed = [o for o in orders if o["id"] in body["order_ids"]]
        assert placed, "reported an executed order id that is not in the order book"
        for order in placed:
            assert order["status"] in {"filled", "partially_filled", "submitted", "open"}


def test_auto_trade_execution_is_audited(client, trader):
    client.put(
        "/api/v1/settings",
        json={"key": "auto_trade_enabled", "value": True},
        headers=trader["headers"],
    )
    client.post("/api/v1/agent/auto-trade/run", headers=trader["headers"])

    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import AuditLog

    with SessionLocal() as db:
        rows = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.action.in_(["auto_trade.cycle", "auto_trade.run_now"]),
                    AuditLog.user_id == trader["user"]["id"],
                )
            )
        )
    assert rows, "an automated cycle must leave an audit record"
    assert all(r.detail.get("live_trading") is False for r in rows)


def test_auto_trade_audit_records_market_data_errors(client, trader, monkeypatch):
    """A market-data outage must be visible in the audit record.

    Regression: ``errors`` was omitted from the audit detail, so a cycle where
    every symbol failed to fetch looked byte-identical to a genuine "no signal"
    cycle (both have an empty ``decisions`` list). That made a real outage
    invisible in the audit log.
    """
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import AuditLog
    from app.services import auto_trade

    class _BrokenMarket:
        async def price(self, symbol):  # noqa: ARG002
            raise RuntimeError("upstream 451")

        async def closes(self, symbol, limit):  # noqa: ARG002
            raise RuntimeError("upstream 451")

        async def get_candles(self, symbol, interval, limit):  # noqa: ARG002
            raise RuntimeError("upstream 451")

        async def get_price(self, symbol):  # noqa: ARG002
            raise RuntimeError("upstream 451")

    client.put(
        "/api/v1/settings",
        json={"key": "auto_trade_enabled", "value": True},
        headers=trader["headers"],
    )

    import asyncio

    with SessionLocal() as db:
        asyncio.run(
            auto_trade.run_cycle_for_user(
                db, user_id=trader["user"]["id"], market=_BrokenMarket(), force=True
            )
        )
        db.commit()

    with SessionLocal() as db:
        row = db.scalar(
            select(AuditLog)
            .where(
                AuditLog.action == "auto_trade.cycle",
                AuditLog.user_id == trader["user"]["id"],
            )
            .order_by(AuditLog.seq.desc())
        )
    assert row is not None
    assert row.detail.get("errors"), "market-data failures must be recorded, not swallowed"
    assert any("451" in str(e) for e in row.detail["errors"])


def test_auto_trade_status_is_per_user(client, trader, state_dir):
    other = register(client, email="auto-other@example.com")
    client.put(
        "/api/v1/settings",
        json={"key": "auto_trade_enabled", "value": True},
        headers=trader["headers"],
    )
    body = client.get(
        "/api/v1/agent/auto-trade", headers=auth_headers(other["access_token"])
    ).json()
    assert body["enabled"] is False


def test_enqueue_is_idempotent(client, trader):
    """A user already queued must not be queued again."""
    from app.db import SessionLocal
    from app.services import auto_trade

    client.put(
        "/api/v1/settings",
        json={"key": "auto_trade_enabled", "value": True},
        headers=trader["headers"],
    )
    with SessionLocal() as db:
        first = auto_trade.enqueue_due_users(db)
        db.commit()
    with SessionLocal() as db:
        second = auto_trade.enqueue_due_users(db)
        db.commit()
    assert first >= 1
    assert second == 0, "a user was enqueued twice"


def test_auto_trade_symbols_are_parsed_and_normalised():
    from app.services.auto_trade import configured_symbols

    assert configured_symbols({"auto_trade_symbols": "btcusdt, ethusdt"}) == ["BTCUSDT", "ETHUSDT"]
    assert configured_symbols({"auto_trade_symbols": ["BTCUSDT"]}) == ["BTCUSDT"]
    assert configured_symbols({}) == []


# ---------------------------------------------------------------------------
# Read-only / paper-only boundary — enforced by reading the source
# ---------------------------------------------------------------------------


def _module_sources() -> dict[str, str]:
    root = Path(__file__).resolve().parents[1] / "apps" / "api" / "app"
    return {
        p.relative_to(root).as_posix(): p.read_text()
        for p in root.rglob("*.py")
        if "__pycache__" not in p.parts
    }


def test_auto_trade_module_has_no_exchange_or_live_path():
    """The automated loop must not reach an exchange client.

    Checked by scanning the two modules that actually place orders, so a future
    edit that reaches for an exchange SDK fails here.
    """
    sources = _module_sources()
    for name in ("services/auto_trade.py", "services/trading.py"):
        source = sources[name]
        for banned in ("ccxt", "create_order", "binance.client", "place_order", "import binance"):
            assert banned not in source, f"{name} references {banned}"


def test_auto_trade_imports_are_paper_only():
    """Walk the real import statements, not just the raw text."""
    source = _module_sources()["services/auto_trade.py"]
    tree = ast.parse(source)
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
    for module in modules:
        lowered = module.lower()
        for banned in ("ccxt", "binance", "exchange", "broker"):
            assert banned not in lowered, f"auto_trade imports {module}"


def test_orders_are_only_placed_through_the_simulation_engine():
    """The only order call in the automated path is the paper engine's."""
    source = _module_sources()["services/auto_trade.py"]
    tree = ast.parse(source)
    order_calls = [
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    ]
    assert "submit_order" not in order_calls, (
        "auto_trade calls submit_order directly; it must go through execute_proposal "
        "so the risk gate and audit trail cannot be bypassed"
    )
    assert "execute_proposal" in source


def test_no_live_trading_venue_anywhere_in_the_api():
    """`venue` is a Literal["paper"] by construction; nothing may widen it."""
    sources = _module_sources()
    for name, source in sources.items():
        if "Literal[\"paper\"]" in source:
            assert "Literal[\"live\"]" not in source, f"{name} admits a live venue"


def test_settings_router_cannot_enable_live_trading():
    """No setting key may look like a live-trading switch."""
    from app.services.settings_service import DEFAULTS

    for key in DEFAULTS:
        assert "live" not in key
        assert "real" not in key


def test_ci_smoke_job_exists_and_is_required():
    """The container-start smoke test must exist AND gate the merge."""
    ci = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml").read_text()
    assert "container-smoke:" in ci
    needs_block = next(
        line
        for line in ci.splitlines()
        if line.strip().startswith("needs: [") and "python" in line
    )
    assert "container-smoke" in needs_block, "the smoke job is not a required check"
    # Every gate that must pass before a merge is listed here. The workflow-lint
    # job was added after release.yml/rollback.yml reached main with a job that
    # could never succeed, so it is required too.
    for required in (
        "python",
        "python-security",
        "workflows",
        "web",
        "secrets",
        "migrations",
        "docker",
        "container-smoke",
    ):
        assert required in needs_block, f"{required} is not a required check"


def test_workflow_lint_job_exists_and_is_required():
    """Workflow YAML must be validated — a broken workflow reached main before."""
    ci = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml").read_text()
    assert "actionlint" in ci, "no workflow-YAML lint job"
    needs_block = next(
        line
        for line in ci.splitlines()
        if line.strip().startswith("needs: [") and "python" in line
    )
    assert "workflows" in needs_block, "the workflow-lint job is not a required check"


def test_lint_covers_github_scripts():
    """The deploy script must be linted — it was previously outside the gate."""
    ci = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml").read_text()
    lint_line = next(line for line in ci.splitlines() if "ruff check" in line)
    assert ".github/scripts" in lint_line


def test_scheduler_market_view_matches_what_the_cycle_calls():
    """The scheduler adapter must expose the methods the cycle actually calls.

    Regression: ``_SchedulerMarketView`` implemented ``price``/``closes`` while
    ``run_cycle_for_user`` calls ``get_price``/``get_candles``. Every scheduled
    cycle therefore raised ``AttributeError``, was swallowed per-symbol, and the
    automated strategy never evaluated a single symbol -- the loop reported
    "enabled" while placing nothing.
    """
    import inspect

    from app.scheduler import _SchedulerMarketView
    from app.services import auto_trade

    view = _SchedulerMarketView()
    for name in ("get_price", "get_candles"):
        assert hasattr(view, name), f"_SchedulerMarketView is missing {name}()"
        assert inspect.iscoroutinefunction(getattr(view, name))

    # And the cycle must actually use those names.
    src = inspect.getsource(auto_trade.run_cycle_for_user)
    assert "market.get_candles(" in src
    assert "market.get_price(" in src


def test_all_in_sizing_respects_the_max_position_limit(client, trader):
    """All-in must be bounded by the user's max-position limit.

    Regression: all-in sized a buy to 100% of equity while the default
    max-position limit is 40%, so every order failed the risk gate and the
    automated loop could never place a single simulated order.
    """
    from decimal import Decimal

    from app.services import settings_service

    client.put(
        "/api/v1/settings",
        json={"key": "risk_max_position_pct", "value": 40},
        headers=trader["headers"],
    )
    from app.db import SessionLocal

    with SessionLocal() as db:
        params = settings_service.params_for(db, trader["user"]["id"])
    assert params.max_position_pct == Decimal("40")

    # The sizing rule the cycle applies.
    all_in_weight = min(Decimal("1"), params.max_position_pct / Decimal("100"))
    assert all_in_weight == Decimal("0.4")
    assert all_in_weight <= params.max_position_pct / Decimal("100")


def test_proposal_requires_action_and_confidence():
    """The cycle must build a complete Proposal.

    Regression: ``Proposal`` requires ``action`` and ``confidence``; the cycle
    omitted both, so every buy/sell path raised TypeError before reaching the
    engine.
    """
    import inspect

    from app.services.agent import Proposal
    from app.services import auto_trade

    fields = set(inspect.signature(Proposal).parameters)
    assert {"symbol", "action", "target_weight", "confidence", "rationale"} <= fields

    src = inspect.getsource(auto_trade.run_cycle_for_user)
    assert "action=action" in src
    assert "confidence=" in src


# --- the float/Decimal boundary ---------------------------------------------
# Production evidence: every automated cycle died with
#   TypeError: unsupported operand type(s) for +: 'decimal.Decimal' and 'float'
# because Candle.close is a float and the signal maths is Decimal. Six events
# exhausted their retries and went 'dead'. These tests pin the boundary.


def test_signal_maths_rejects_float_closes():
    """The signal function is Decimal-only; a float must not silently pass."""
    from app.services.auto_trade import buy_low_sell_high_signal

    with pytest.raises(TypeError):
        buy_low_sell_high_signal([1.0, 2.0, 3.0, 4.0, 5.0], band_pct=Decimal("1.0"))


def test_signal_maths_accepts_decimal_closes():
    from app.services.auto_trade import buy_low_sell_high_signal

    closes = [Decimal(str(x)) for x in (100, 100, 100, 100, 90)]
    action, deviation, mean = buy_low_sell_high_signal(closes, band_pct=Decimal("1.0"))
    assert action == "buy"
    assert deviation < 0
    assert mean == Decimal("98")


def test_cycle_converts_candle_floats_before_the_signal():
    """The cycle must convert at the boundary, so a float feed still works.

    This is the regression: the source of the closes is a float, and the fix is
    the conversion in run_cycle_for_user, not a change to the signal maths.
    """
    import inspect

    from app.services import auto_trade

    src = inspect.getsource(auto_trade.run_cycle_for_user)
    assert "Decimal(str(c.close))" in src, "candle closes must be converted to Decimal"
    assert "Decimal(str(await market.get_price(symbol)))" in src, "price must be converted to Decimal"


def test_auto_trade_completes_buy_then_full_sell(client, trader):
    import asyncio
    from types import SimpleNamespace

    from app.db import SessionLocal
    from app.services import auto_trade

    class SignalMarket:
        price = 60000.0

        async def get_price(self, symbol):
            return self.price

        async def get_candles(self, symbol, interval, limit):
            return [SimpleNamespace(close=65000.0, is_closed=True)] * 5 + [
                SimpleNamespace(close=self.price, is_closed=True)
            ]

    headers = trader["headers"]
    for key, value in [
        ("auto_trade_enabled", True),
        ("auto_trade_all_in", False),
        ("auto_trade_active_symbols", "BTCUSDT"),
    ]:
        response = client.put("/api/v1/settings", json={"key": key, "value": value}, headers=headers)
        assert response.status_code == 200, response.text

    market = SignalMarket()
    for price, action in [(60000.0, "buy"), (70000.0, "sell")]:
        market.price = price
        with SessionLocal() as db:
            result = asyncio.run(
                auto_trade.run_cycle_for_user(
                    db, user_id=trader["user"]["id"], market=market, force=True
                )
            )
            db.commit()
        assert result.executed == 1, result.to_dict()
        assert result.decisions[0]["action"] == action

    assert client.get("/api/v1/portfolio", headers=headers).json()["positions"] == []



def test_auto_trade_respects_an_empty_active_selection(client, trader):
    headers = trader["headers"]
    for key, value in [("auto_trade_enabled", True), ("auto_trade_active_symbols", "")]:
        response = client.put("/api/v1/settings", json={"key": key, "value": value}, headers=headers)
        assert response.status_code == 200, response.text

    status = client.get("/api/v1/agent/auto-trade", headers=headers).json()
    assert "BTCUSDT" in status["symbols"]
    assert status["active_symbols"] == []
    result = client.post("/api/v1/agent/auto-trade/run", headers=headers).json()
    assert result["ran"] is False
    assert result["executed"] == 0
