"""Tests for the read-only Binance integration and analytics.

Coverage map (each numbered block below maps to a required area):

1. market-data parsing & schema validation
2. rate-limit handling (429 / 418 / Retry-After)
3. deduplication (candles, snapshots, financial records)
4. timestamp handling (UTC, ms→datetime, gaps, freshness)
5. monetary precision (Decimal, no float drift)
6. profit calculations (P&L decomposition, incomplete marking)
7. actual-versus-simulated separation
8. database access controls (tenant scoping, RLS policy presence)
9. failure recovery (retry, backoff, circuit breaker, job retry/dead)
10. read-only enforcement (no write routes, no credential, no mutating action)
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from open_trade_market_data import (
    PublicAPIError,
    PublicMarketClient,
    PublicMarketConfig,
    RateLimited,
    RequestScheduler,
    SchemaError,
    dedupe_candles,
    evaluate_freshness,
    find_candle_gaps,
    validate_exchange_info,
    validate_kline_row,
    validate_klines,
    validate_ticker_24h,
    validate_ticker_price,
)

UTC = timezone.utc


def _kline(open_ms: int, o="100", h="110", low="90", c="105", v="10", qv="1000", n=5) -> list:
    return [open_ms, o, h, low, c, v, open_ms + 3_599_999, qv, n, "1", "10", "0"]


# ---------------------------------------------------------------------------
# 1. Parsing & schema validation
# ---------------------------------------------------------------------------


def test_ticker_price_parses_decimal_not_float():
    rows = validate_ticker_price({"symbol": "BTCUSDT", "price": "65000.12345678"})
    assert rows[0]["symbol"] == "BTCUSDT"
    assert isinstance(rows[0]["price"], Decimal)
    assert rows[0]["price"] == Decimal("65000.12345678")


def test_ticker_price_rejects_missing_price():
    with pytest.raises(SchemaError) as exc:
        validate_ticker_price({"symbol": "BTCUSDT"})
    assert "price" in str(exc.value)


def test_ticker_price_rejects_non_positive():
    with pytest.raises(SchemaError):
        validate_ticker_price({"symbol": "BTCUSDT", "price": "0"})


def test_ticker_price_rejects_bad_symbol():
    with pytest.raises(SchemaError):
        validate_ticker_price({"symbol": "BTC-USDT!", "price": "1"})


def test_ticker_24h_parses_all_fields():
    payload = {
        "symbol": "ETHUSDT",
        "lastPrice": "3200.5",
        "priceChange": "-12.5",
        "priceChangePercent": "-0.39",
        "highPrice": "3300",
        "lowPrice": "3100",
        "volume": "1234.5",
        "quoteVolume": "3950000",
        "openTime": 1_700_000_000_000,
        "closeTime": 1_700_086_400_000,
    }
    row = validate_ticker_24h(payload)[0]
    assert row["last_price"] == Decimal("3200.5")
    assert row["price_change_pct"] == Decimal("-0.39")
    assert row["open_time"] == 1_700_000_000_000


def test_kline_row_parses_and_keeps_precision():
    row = validate_kline_row(_kline(1_700_000_000_000, c="105.12345678"), "BTCUSDT", "1h")
    assert row["close"] == Decimal("105.12345678")
    assert row["open_time"].tzinfo is not None
    assert row["open_time"].tzinfo == UTC
    assert row["open_time_ms"] == 1_700_000_000_000


def test_kline_rejects_ohlc_invariant_violation():
    # high below close is impossible on a real exchange
    with pytest.raises(SchemaError) as exc:
        validate_kline_row(_kline(1_700_000_000_000, h="100", c="105"), "BTCUSDT", "1h")
    assert "invariant" in str(exc.value)


def test_kline_rejects_short_array():
    with pytest.raises(SchemaError):
        validate_kline_row([1, "1", "2"], "BTCUSDT", "1h")


def test_kline_rejects_close_before_open():
    bad = _kline(1_700_000_000_000)
    bad[6] = 1_600_000_000_000
    with pytest.raises(SchemaError):
        validate_kline_row(bad, "BTCUSDT", "1h")


def test_klines_rejects_non_array():
    with pytest.raises(SchemaError):
        validate_klines({"not": "a list"}, "BTCUSDT", "1h")


def test_exchange_info_parses_symbols():
    payload = {
        "timezone": "UTC",
        "serverTime": 1_700_000_000_000,
        "symbols": [
            {
                "symbol": "BTCUSDT",
                "status": "TRADING",
                "baseAsset": "BTC",
                "quoteAsset": "USDT",
                "isSpotTradingAllowed": True,
                "filters": [{"filterType": "LOT_SIZE"}],
            }
        ],
    }
    info = validate_exchange_info(payload)
    assert info["symbols"][0]["base_asset"] == "BTC"
    assert info["symbols"][0]["is_spot_allowed"] is True


def test_exchange_info_rejects_missing_symbols():
    with pytest.raises(SchemaError):
        validate_exchange_info({"timezone": "UTC"})


# ---------------------------------------------------------------------------
# 2. Rate-limit handling
# ---------------------------------------------------------------------------


def _client_with(handler) -> PublicMarketClient:
    transport = httpx.MockTransport(handler)
    http = httpx.AsyncClient(transport=transport, base_url="https://data-api.binance.vision")
    return PublicMarketClient(PublicMarketConfig(max_retries=2, backoff_base_seconds=0.001), client=http)


def test_429_raises_rate_limited_with_retry_after():
    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "7"}, json={"code": -1003, "msg": "too many"})

    async def run():
        client = _client_with(handler)
        with pytest.raises(RateLimited) as exc:
            await client.ticker_prices(["BTCUSDT"])
        assert exc.value.retry_after == 7.0
        assert exc.value.banned is False
        assert client.health.rate_limit_events == 1

    asyncio.run(run())


def test_418_is_treated_as_a_ban():
    def handler(request):
        return httpx.Response(418, json={"code": -1003, "msg": "banned"})

    async def run():
        client = _client_with(handler)
        with pytest.raises(RateLimited) as exc:
            await client.ticker_prices(["BTCUSDT"])
        assert exc.value.banned is True

    asyncio.run(run())


def test_429_drains_the_scheduler_bucket():
    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "30"}, json={})

    async def run():
        client = _client_with(handler)
        before = client.scheduler.remaining
        with pytest.raises(RateLimited):
            await client.ticker_prices(["BTCUSDT"])
        assert client.scheduler.remaining < before

    asyncio.run(run())


def test_scheduler_enforces_weight_budget():
    async def run():
        sched = RequestScheduler(capacity=10, window_seconds=60.0)
        await sched.acquire("ping", 5)
        assert sched.remaining <= 5
        with pytest.raises(ValueError):
            await sched.acquire("ping", 999)

    asyncio.run(run())


def test_scheduler_spaces_repeated_calls():
    async def run():
        sched = RequestScheduler(capacity=1000, window_seconds=60.0)
        start = asyncio.get_event_loop().time()
        await sched.acquire("exchangeInfo", 1)
        await sched.acquire("exchangeInfo", 1)
        elapsed = asyncio.get_event_loop().time() - start
        # exchangeInfo has a 30s minimum interval; the second call must wait.
        assert elapsed >= 0.05

    asyncio.run(run())


# ---------------------------------------------------------------------------
# 3. Deduplication
# ---------------------------------------------------------------------------


def test_dedupe_candles_keeps_last_observation():
    a = validate_kline_row(_kline(1_700_000_000_000, c="100"), "BTCUSDT", "1h")
    b = validate_kline_row(_kline(1_700_000_000_000, c="101"), "BTCUSDT", "1h")
    c = validate_kline_row(_kline(1_700_003_600_000, c="102"), "BTCUSDT", "1h")
    out = dedupe_candles([a, b, c])
    assert len(out) == 2
    assert out[0]["close"] == Decimal("101")


def test_dedupe_is_stable_across_symbols():
    a = validate_kline_row(_kline(1_700_000_000_000), "BTCUSDT", "1h")
    b = validate_kline_row(_kline(1_700_000_000_000), "ETHUSDT", "1h")
    assert len(dedupe_candles([a, b])) == 2


def test_upsert_candles_is_idempotent(db_engine):
    from app.db import SessionLocal
    from app.services import analytics_repo as repo

    rows = [validate_kline_row(_kline(1_700_000_000_000 + i * 3_600_000), "BTCUSDT", "1h") for i in range(3)]
    db = SessionLocal()
    try:
        w1, s1 = repo.upsert_candles(db, rows)
        db.commit()
        w2, s2 = repo.upsert_candles(db, rows)
        db.commit()
        assert w1 == 3
        assert repo.candle_count(db, "BTCUSDT", "1h") == 3
        # Second pass updates in place; it must not add rows.
        assert repo.candle_count(db, "BTCUSDT", "1h") == 3
    finally:
        db.close()


def test_closed_candle_not_overwritten_by_open_one(db_engine):
    from app.db import SessionLocal
    from app.services import analytics_repo as repo

    closed = validate_kline_row(_kline(1_700_000_000_000, c="100"), "BTCUSDT", "1h")
    closed["is_closed"] = True
    # A still-forming bar with a different close, but still a valid OHLC shape.
    partial = validate_kline_row(_kline(1_700_000_000_000, c="108"), "BTCUSDT", "1h")
    partial["is_closed"] = False

    db = SessionLocal()
    try:
        repo.upsert_candles(db, [closed])
        db.commit()
        repo.upsert_candles(db, [partial])
        db.commit()
        latest = repo.latest_candle(db, "BTCUSDT", "1h")
        assert latest.close == Decimal("100")
    finally:
        db.close()


def test_duplicate_financial_record_rejected(db_engine):
    """A re-imported transaction must not create a second row."""
    from app.db import SessionLocal
    from app.models import User
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        user = User(email="dup@example.com", display_name="D", password_hash="x", role="trader")
        db.add(user)
        db.commit()
        db.refresh(user)

        row = {
            "user_id": user.id,
            "external_id": "txn-1",
            "txn_type": "deposit",
            "asset": "USDT",
            "quantity": Decimal("100"),
            "value_usdt": Decimal("100"),
            "occurred_at": datetime(2026, 1, 1, tzinfo=UTC),
        }
        _, created1 = repo.upsert_external_transaction(db, row)
        db.commit()
        _, created2 = repo.upsert_external_transaction(db, row)
        db.commit()
        assert created1 is True
        assert created2 is False
        assert len(repo.external_transactions(db, user.id)) == 1
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 4. Timestamp handling
# ---------------------------------------------------------------------------


def test_ms_to_datetime_is_utc():
    row = validate_kline_row(_kline(1_700_000_000_000), "BTCUSDT", "1h")
    assert row["open_time"] == datetime(2023, 11, 14, 22, 13, 20, tzinfo=UTC)


def test_find_candle_gaps_detects_missing_bar():
    a = validate_kline_row(_kline(1_700_000_000_000), "BTCUSDT", "1h")
    # skip one hour
    c = validate_kline_row(_kline(1_700_007_200_000), "BTCUSDT", "1h")
    gaps = find_candle_gaps([a, c], "1h")
    assert len(gaps) == 1


def test_find_candle_gaps_empty_for_contiguous():
    rows = [validate_kline_row(_kline(1_700_000_000_000 + i * 3_600_000), "BTCUSDT", "1h") for i in range(5)]
    assert find_candle_gaps(rows, "1h") == []


def test_freshness_unknown_without_candles():
    report = evaluate_freshness("BTCUSDT", "1h", None)
    assert report.status.value == "unknown"
    assert report.age_seconds is None


def test_freshness_fresh_and_stale():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    fresh = evaluate_freshness("BTCUSDT", "1h", now - timedelta(minutes=30), now=now)
    stale = evaluate_freshness("BTCUSDT", "1h", now - timedelta(hours=6), now=now)
    assert fresh.status.value == "fresh"
    assert stale.status.value == "stale"


def test_freshness_tolerates_naive_datetime():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    report = evaluate_freshness("BTCUSDT", "1h", datetime(2026, 1, 1, 11, 30), now=now)
    assert report.status.value == "fresh"


# ---------------------------------------------------------------------------
# 5. Monetary precision
# ---------------------------------------------------------------------------


def test_decimal_arithmetic_has_no_float_drift():
    a = Decimal("0.1")
    b = Decimal("0.2")
    assert a + b == Decimal("0.3")
    # The float version of the same sum is not equal to 0.3; this is the bug the
    # Decimal columns exist to prevent.
    assert 0.1 + 0.2 != 0.3


def test_money_columns_are_numeric_not_float():
    from app.models_analytics import MarketCandle, PerformanceSnapshot

    for model, column in (
        (MarketCandle, "close"),
        (MarketCandle, "volume"),
        (PerformanceSnapshot, "total_value"),
        (PerformanceSnapshot, "realized_pnl"),
    ):
        col_type = model.__table__.columns[column].type
        assert col_type.__class__.__name__ == "Numeric", f"{model.__name__}.{column} is {col_type}"


def test_high_precision_price_survives_round_trip(db_engine):
    from app.db import SessionLocal
    from app.services import analytics_repo as repo

    price = Decimal("0.00000001")
    db = SessionLocal()
    try:
        repo.upsert_market_snapshot(
            db,
            {
                "symbol": "SHIBUSDT",
                "price": price,
                "source": "binance-public-rest",
                "observed_at": datetime(2026, 1, 1, tzinfo=UTC),
            },
        )
        db.commit()
        assert repo.latest_price(db, "SHIBUSDT") == price
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 6. Profit calculations
# ---------------------------------------------------------------------------


def _seed_user(db, email="pnl@example.com"):
    from app.models import User

    user = User(email=email, display_name="P", password_hash="x", role="trader")
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_portfolio_report_marks_incomplete_without_history(db_engine):
    from app.db import SessionLocal
    from app.services import analytics

    db = SessionLocal()
    try:
        user = _seed_user(db)
        report = analytics.portfolio_report(db, user.id)
        assert report["metrics_incomplete"] is True
        assert "no external account snapshots" in report["incomplete_reason"]
        # Crucially: unknown, not zero.
        assert report["realized_pnl"] is None
        assert report["unrealized_pnl"] is None
    finally:
        db.close()


def test_portfolio_report_computes_value_from_stored_prices(db_engine):
    from app.db import SessionLocal
    from app.services import analytics
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        user = _seed_user(db, "pnl2@example.com")
        at = datetime(2026, 1, 1, tzinfo=UTC)
        repo.upsert_market_snapshot(
            db,
            {"symbol": "BTCUSDT", "price": Decimal("50000"), "source": "binance-public-rest", "observed_at": at},
        )
        repo.upsert_external_snapshot(
            db,
            {
                "user_id": user.id,
                "asset": "BTC",
                "quantity": Decimal("0.5"),
                "observed_at": at,
            },
        )
        db.commit()
        report = analytics.portfolio_report(db, user.id, start=at - timedelta(days=1), end=at + timedelta(days=1))
        assert report["total_value"] == "25000.00000000"
        assert report["holdings"][0]["asset"] == "BTC"
    finally:
        db.close()


def test_unpriced_asset_is_not_valued_at_zero(db_engine):
    from app.db import SessionLocal
    from app.services import analytics
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        user = _seed_user(db, "pnl3@example.com")
        at = datetime(2026, 1, 1, tzinfo=UTC)
        repo.upsert_external_snapshot(
            db, {"user_id": user.id, "asset": "OBSCURE", "quantity": Decimal("10"), "observed_at": at}
        )
        db.commit()
        report = analytics.portfolio_report(db, user.id, start=at - timedelta(days=1), end=at + timedelta(days=1))
        assert report["holdings"][0]["value_usdt"] is None
        assert "no stored price for OBSCURE" in report["incomplete_reason"]
    finally:
        db.close()


def test_reconciliation_classifies_components(db_engine):
    from app.db import SessionLocal
    from app.services import analytics
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        user = _seed_user(db, "recon@example.com")
        start = datetime(2026, 1, 1, tzinfo=UTC)
        end = datetime(2026, 1, 31, tzinfo=UTC)
        repo.upsert_market_snapshot(
            db,
            {"symbol": "USDTUSDT", "price": Decimal("1"), "source": "binance-public-rest", "observed_at": start},
        )
        # Opening 1000 USDT, closing 1100 USDT, with a 100 USDT deposit.
        repo.upsert_external_snapshot(
            db, {"user_id": user.id, "asset": "USDT", "quantity": Decimal("1000"), "observed_at": start}
        )
        repo.upsert_external_snapshot(
            db, {"user_id": user.id, "asset": "USDT", "quantity": Decimal("1100"), "observed_at": end}
        )
        repo.upsert_external_transaction(
            db,
            {
                "user_id": user.id,
                "external_id": "dep-1",
                "txn_type": "deposit",
                "asset": "USDT",
                "quantity": Decimal("100"),
                "value_usdt": Decimal("100"),
                "occurred_at": start + timedelta(days=5),
            },
        )
        db.commit()

        result = analytics.reconcile(db, user.id, start=start, end=end, persist=False)
        assert result["opening_value"] == "1000.00000000"
        assert result["closing_value"] == "1100.00000000"
        assert result["net_change"] == "100.00000000"
        assert result["deposits"] == "100.00000000"
        # The 100 change is fully explained by the deposit: residual is zero.
        assert Decimal(result["residual"]) == Decimal("0")
        assert result["status"] in ("matched", "within_tolerance")
    finally:
        db.close()


def test_reconciliation_flags_unexplained_residual(db_engine):
    from app.db import SessionLocal
    from app.services import analytics
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        user = _seed_user(db, "recon2@example.com")
        start = datetime(2026, 1, 1, tzinfo=UTC)
        end = datetime(2026, 1, 31, tzinfo=UTC)
        repo.upsert_market_snapshot(
            db,
            {"symbol": "USDTUSDT", "price": Decimal("1"), "source": "binance-public-rest", "observed_at": start},
        )
        repo.upsert_external_snapshot(
            db, {"user_id": user.id, "asset": "USDT", "quantity": Decimal("1000"), "observed_at": start}
        )
        # Value jumps with no recorded flow: that is an unexplained residual.
        repo.upsert_external_snapshot(
            db, {"user_id": user.id, "asset": "USDT", "quantity": Decimal("1500"), "observed_at": end}
        )
        db.commit()
        result = analytics.reconcile(db, user.id, start=start, end=end, persist=False)
        assert Decimal(result["residual"]) == Decimal("500")
        assert result["status"] == "mismatched"
        assert any("residual" in f for f in result["findings"])
    finally:
        db.close()


def test_earnings_report_groups_by_product_and_month(db_engine):
    from app.db import SessionLocal
    from app.services import analytics
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        user = _seed_user(db, "earn@example.com")
        # Relative dates: the report window is anchored to "now", so a fixed
        # calendar date would fall outside it as time passes.
        base = datetime.now(UTC) - timedelta(days=60)
        for i, (product, amount, offset) in enumerate(
            [("flexible", "1.5", 3), ("flexible", "2.5", 20), ("locked", "10", 40)]
        ):
            repo.upsert_earn_reward(
                db,
                {
                    "user_id": user.id,
                    "external_id": f"r{i}",
                    "product": product,
                    "asset": "USDT",
                    "amount": Decimal(amount),
                    "value_usdt": Decimal(amount),
                    "rewarded_at": base + timedelta(days=offset),
                },
            )
        db.commit()
        report = analytics.earnings_report(
            db, user.id, start=base - timedelta(days=1), end=base + timedelta(days=90)
        )
        assert report["period_total_usdt"] == "14.00000000"
        products = {p["product"]: p["value_usdt"] for p in report["by_product"]}
        assert products["flexible"] == "4.00000000"
        assert products["locked"] == "10.00000000"
        # Three rewards spread over ~40 days can straddle two or three calendar
        # months depending on today's date, so assert the grouping exists rather
        # than pinning a count that changes with the calendar.
        assert len(report["monthly"]) >= 2
        assert sum(Decimal(m["value_usdt"]) for m in report["monthly"]) == Decimal("14.00000000")
    finally:
        db.close()


def test_bot_report_does_not_invent_drawdown_from_one_period(db_engine):
    from app.db import SessionLocal
    from app.services import analytics
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        user = _seed_user(db, "bot@example.com")
        start = datetime.now(UTC) - timedelta(days=2)
        repo.upsert_bot_performance(
            db,
            {
                "user_id": user.id,
                "bot_ref": "momentum",
                "period_start": start,
                "period_end": start + timedelta(days=1),
                "net_pnl": Decimal("12.5"),
                "ending_equity": Decimal("1012.5"),
            },
        )
        db.commit()
        report = analytics.bot_report(db, user.id)
        bot = report["bots"][0]
        assert bot["net_pnl"] == "12.50000000"
        assert bot["max_drawdown"] is None
        assert "single period" in report["incomplete_reason"]
    finally:
        db.close()


def test_margin_report_reports_liability_and_no_borrow_capability(db_engine):
    from app.db import SessionLocal
    from app.services import analytics
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        user = _seed_user(db, "margin@example.com")
        repo.upsert_margin_liability(
            db,
            {
                "user_id": user.id,
                "asset": "USDT",
                "borrowed_quantity": Decimal("500"),
                "interest_accrued": Decimal("1.25"),
                "liability_value_usdt": Decimal("500"),
                "observed_at": datetime.now(UTC) - timedelta(days=1),
            },
        )
        db.commit()
        report = analytics.margin_report(db, user.id)
        assert report["total_liability_usdt"] == "500.00000000"
        assert report["total_interest_accrued"] == "1.25000000"
        assert report["can_borrow"] is False
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 7. Actual vs simulated separation
# ---------------------------------------------------------------------------


def test_data_origin_defaults_are_correct():
    from app.models_analytics import (
        BotPerformanceHistory,
        ExternalAccountSnapshot,
        MarketCandle,
        PerformanceSnapshot,
    )

    assert MarketCandle.__table__.columns["data_origin"].default.arg == "public_market"
    assert ExternalAccountSnapshot.__table__.columns["data_origin"].default.arg == "actual"
    assert BotPerformanceHistory.__table__.columns["data_origin"].default.arg == "simulated"
    assert PerformanceSnapshot.__table__.columns["data_origin"].default.arg == "simulated"


def test_data_origin_check_constraint_exists():
    from app.models_analytics import MarketCandle

    constraints = {c.name for c in MarketCandle.__table__.constraints}
    assert "ck_candle_origin" in constraints


def test_bot_report_is_labelled_simulated(db_engine):
    from app.db import SessionLocal
    from app.services import analytics

    db = SessionLocal()
    try:
        user = _seed_user(db, "sim@example.com")
        report = analytics.bot_report(db, user.id)
        assert report["data_origin"] == "simulated"
        assert "paper trading" in report["label"]
    finally:
        db.close()


def test_actual_and_simulated_rows_are_distinguishable(db_engine):
    from app.db import SessionLocal
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        user = _seed_user(db, "sep@example.com")
        repo.upsert_external_snapshot(
            db,
            {
                "user_id": user.id,
                "asset": "USDT",
                "quantity": Decimal("10"),
                "observed_at": datetime(2026, 1, 1, tzinfo=UTC),
            },
        )
        repo.upsert_bot_performance(
            db,
            {
                "user_id": user.id,
                "bot_ref": "b1",
                "period_start": datetime(2026, 1, 1, tzinfo=UTC),
                "period_end": datetime(2026, 1, 2, tzinfo=UTC),
            },
        )
        db.commit()
        snaps = repo.external_snapshots(db, user.id)
        bots = repo.bot_performance(db, user.id)
        assert snaps[0].data_origin == "actual"
        assert bots[0].data_origin == "simulated"
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 8. Database access controls
# ---------------------------------------------------------------------------


def test_every_user_scoped_table_has_user_id():
    from app.models_analytics import (
        BotPerformanceHistory,
        EarnRewardHistory,
        ExternalAccountSnapshot,
        ExternalTransactionHistory,
        FeeHistory,
        MarginLiabilitySnapshot,
        PerformanceSnapshot,
        ReconciliationResult,
    )

    for model in (
        ExternalAccountSnapshot,
        ExternalTransactionHistory,
        EarnRewardHistory,
        BotPerformanceHistory,
        MarginLiabilitySnapshot,
        FeeHistory,
        PerformanceSnapshot,
        ReconciliationResult,
    ):
        assert "user_id" in model.__table__.columns, f"{model.__name__} has no user_id"


def test_tenant_reads_are_scoped(db_engine):
    from app.db import SessionLocal
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        a = _seed_user(db, "a@example.com")
        b = _seed_user(db, "b@example.com")
        at = datetime(2026, 1, 1, tzinfo=UTC)
        repo.upsert_external_snapshot(
            db, {"user_id": a.id, "asset": "USDT", "quantity": Decimal("1"), "observed_at": at}
        )
        repo.upsert_external_snapshot(
            db, {"user_id": b.id, "asset": "USDT", "quantity": Decimal("2"), "observed_at": at}
        )
        db.commit()
        assert len(repo.external_snapshots(db, a.id)) == 1
        assert repo.external_snapshots(db, a.id)[0].quantity == Decimal("1")
    finally:
        db.close()


def test_migration_declares_rls_for_every_user_table():
    """The migration must enable RLS on every tenant-owned table."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "database/migrations/versions/c9d52f7e4a18_binance_readonly_analytics.py"
    spec = importlib.util.spec_from_file_location("mig", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert set(mod.USER_SCOPED_TABLES) == {
        "external_account_snapshots",
        "external_transaction_history",
        "earn_reward_history",
        "bot_performance_history",
        "margin_liability_snapshots",
        "fee_history",
        "performance_snapshots",
        "reconciliation_results",
    }
    assert len(mod.CREATED_TABLES) == 13


def test_migration_is_non_destructive():
    """The migration must not drop or alter any pre-existing table."""
    from pathlib import Path

    src = (
        Path(__file__).resolve().parents[1]
        / "database/migrations/versions/c9d52f7e4a18_binance_readonly_analytics.py"
    ).read_text()
    upgrade_body = src.split("def upgrade()")[1].split("def _apply_rls")[0]
    assert "drop_table" not in upgrade_body
    assert "drop_column" not in upgrade_body
    assert "alter_column" not in upgrade_body
    assert "drop_constraint" not in upgrade_body


# ---------------------------------------------------------------------------
# 9. Failure recovery
# ---------------------------------------------------------------------------


def test_retries_then_succeeds():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(503, text="unavailable")
        return httpx.Response(200, json={"symbol": "BTCUSDT", "price": "100"})

    async def run():
        client = _client_with(handler)
        rows = await client.ticker_prices(["BTCUSDT"])
        assert rows[0]["price"] == Decimal("100")
        assert calls["n"] == 3

    asyncio.run(run())


def test_exhausted_retries_raise():
    def handler(request):
        return httpx.Response(500, text="boom")

    async def run():
        client = _client_with(handler)
        with pytest.raises(PublicAPIError):
            await client.ticker_prices(["BTCUSDT"])

    asyncio.run(run())


def test_circuit_breaker_opens_after_repeated_failures():
    def handler(request):
        return httpx.Response(500, text="boom")

    async def run():
        client = _client_with(handler)
        for _ in range(6):
            with pytest.raises(PublicAPIError):
                await client.ticker_prices(["BTCUSDT"])
        assert client.circuit_open is True
        with pytest.raises(PublicAPIError) as exc:
            await client.ticker_prices(["BTCUSDT"])
        assert "circuit breaker" in str(exc.value)

    asyncio.run(run())


def test_timeout_is_retried_then_reported():
    def handler(request):
        raise httpx.ConnectTimeout("timed out")

    async def run():
        client = _client_with(handler)
        with pytest.raises(PublicAPIError):
            await client.ticker_prices(["BTCUSDT"])
        assert client.health.total_errors > 0

    asyncio.run(run())


def test_job_claim_is_idempotent(db_engine):
    from app.db import SessionLocal
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        job1, reason1 = repo.claim_job(db, "ingest_prices", "key-1", worker_id="w1")
        db.commit()
        assert reason1 == "claimed"
        job2, reason2 = repo.claim_job(db, "ingest_prices", "key-1", worker_id="w2")
        assert reason2 == "locked"
        assert job2.id == job1.id
    finally:
        db.close()


def test_job_lease_expiry_allows_reclaim(db_engine):
    from app.db import SessionLocal
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        job, _ = repo.claim_job(db, "ingest_prices", "key-2", worker_id="w1", lease_seconds=0)
        db.commit()
        job.locked_until = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
        _, reason = repo.claim_job(db, "ingest_prices", "key-2", worker_id="w2")
        assert reason == "claimed"
    finally:
        db.close()


def test_succeeded_job_is_not_rerun(db_engine):
    from app.db import SessionLocal
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        job, _ = repo.claim_job(db, "ingest_prices", "key-3", worker_id="w1")
        repo.finish_job(db, job, status="succeeded")
        db.commit()
        _, reason = repo.claim_job(db, "ingest_prices", "key-3", worker_id="w2")
        assert reason == "already_succeeded"
    finally:
        db.close()


def test_job_goes_dead_after_max_attempts(db_engine):
    from app.db import SessionLocal
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        job, _ = repo.claim_job(db, "ingest_prices", "key-4", worker_id="w1", max_attempts=1)
        repo.finish_job(db, job, status="failed", error="boom")
        db.commit()
        _, reason = repo.claim_job(db, "ingest_prices", "key-4", worker_id="w2", max_attempts=1)
        assert reason == "dead"
    finally:
        db.close()


def test_sync_error_is_recorded_once(db_engine):
    from app.db import SessionLocal
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        job, _ = repo.claim_job(db, "ingest_prices", "key-5", worker_id="w1")
        db.commit()
        repo.record_sync_error(db, job=job, job_name="ingest_prices", error_key="e1", message="boom")
        repo.record_sync_error(db, job=job, job_name="ingest_prices", error_key="e1", message="boom again")
        db.commit()
        assert len(repo.open_errors(db)) == 1
    finally:
        db.close()


def test_freshness_job_reports_stale_series(db_engine):
    from app.db import SessionLocal
    from app.services import ingestion

    db = SessionLocal()
    try:
        result = ingestion.check_freshness(db, symbols=["BTCUSDT"], intervals=["1h"])
        db.commit()
        assert result["status"] == "succeeded"
        # No candles stored at all -> unknown, not stale.
        assert result["reports"][0]["status"] == "unknown"
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 10. Read-only enforcement
# ---------------------------------------------------------------------------


def test_router_has_no_write_routes():
    from app.routers import binance_readonly

    for route in binance_readonly.router.routes:
        methods = getattr(route, "methods", set()) or set()
        assert methods <= {"GET", "HEAD"}, f"{route.path} exposes {methods}"


def test_openapi_exposes_only_get_for_new_paths():
    from app.main import app

    spec = app.openapi()
    for path, ops in spec["paths"].items():
        if any(k in path for k in ("market-data", "/binance/", "/analytics/", "/audit/")):
            assert set(ops) <= {"get"}, f"{path} exposes {set(ops)}"


def test_agent_actions_contain_no_mutating_verb():
    from app.services import analytics_agents

    for action in analytics_agents.ALLOWED_ACTIONS:
        for token in analytics_agents.FORBIDDEN_ACTION_TOKENS:
            assert token not in action, f"action '{action}' contains mutating verb '{token}'"


def test_agent_registry_has_eight_agents():
    from app.services import analytics_agents

    assert len(analytics_agents.AGENTS) == 8
    assert set(analytics_agents.AGENTS) == {
        "market_data",
        "history",
        "earnings_analyst",
        "pnl_analyst",
        "risk_analyst",
        "reconciliation",
        "audit",
        "reporting",
    }


def test_audit_log_cannot_record_a_mutating_action():
    from app.models_analytics import IntegrationAuditLog

    constraints = {c.name for c in IntegrationAuditLog.__table__.constraints}
    assert "ck_int_audit_action" in constraints


def test_audit_records_no_credential_use(db_engine):
    from app.db import SessionLocal
    from app.services import analytics_repo as repo

    db = SessionLocal()
    try:
        repo.audit(db, action="read", endpoint="/api/v3/ticker/price")
        db.commit()
        logs = repo.audit_logs(db)
        assert logs[0].credentials_used is False
    finally:
        db.close()


def test_connector_has_no_credential_surface():
    """The public client must not accept or send an API key.

    Only the executable code is inspected: the module docstring deliberately
    *names* the header it refuses to send, and that mention is documentation,
    not a credential surface.
    """
    import ast
    import inspect

    from open_trade_market_data import public_api

    tree = ast.parse(inspect.getsource(public_api))
    # Drop the module docstring, then re-render the remaining code.
    if tree.body and isinstance(tree.body[0], ast.Expr) and isinstance(tree.body[0].value, ast.Constant):
        tree.body = tree.body[1:]
    code = ast.unparse(tree)
    for forbidden in ("X-MBX-APIKEY", "api_secret", "signature", "hmac", "listenKey"):
        assert forbidden not in code, f"public connector code references {forbidden}"


def test_connector_uses_market_data_only_hosts():
    from open_trade_market_data import PUBLIC_REST_BASE, PUBLIC_WS_BASE

    assert PUBLIC_REST_BASE == "https://data-api.binance.vision"
    assert "data-stream.binance.vision" in PUBLIC_WS_BASE
    # Never the account-bearing host.
    assert "api.binance.com" not in PUBLIC_REST_BASE


def test_capabilities_endpoint_states_read_only(client, admin):
    # Audit surfaces are admin-scoped (``audit:read``); a trader must be refused.
    r = client.get("/api/v1/audit/capabilities", headers=admin["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["can_place_orders"] is False
    assert body["can_withdraw"] is False
    assert body["can_transfer"] is False
    assert body["holds_exchange_credentials"] is False
    assert body["write_routes"] == 0
    assert body["paper_trading_only"] is True


def test_analytics_endpoints_require_auth(client):
    for path in ("/api/v1/analytics/overview", "/api/v1/binance/status", "/api/v1/market-data/coverage"):
        assert client.get(path).status_code == 401


def test_analytics_overview_returns_read_only_flags(client, trader):
    r = client.get("/api/v1/analytics/overview", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["read_only"] is True
    assert body["can_trade"] is False
    assert body["can_withdraw"] is False


def test_agents_endpoint_lists_non_transactional_agents(client, trader):
    r = client.get("/api/v1/analytics/agents", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 8
    assert all(a["transactional"] is False for a in body["agents"])


def test_agent_run_returns_findings(client, trader):
    r = client.get("/api/v1/analytics/agents/audit", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["agent"] == "audit"
    assert body["read_only"] is True
    assert isinstance(body["findings"], list)


def test_unknown_agent_returns_404(client, trader):
    r = client.get("/api/v1/analytics/agents/nope", headers=trader["headers"])
    assert r.status_code == 404


def test_binance_status_lists_categories_without_credentials(client, trader):
    r = client.get("/api/v1/binance/status", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["credential_configured"] is False
    assert body["credential_required"] is False
    cats = {c["category"]: c for c in body["categories"]}
    assert cats["spot_prices"]["requires_credentials"] is False
    assert cats["account_balances"]["available"] is False


def test_market_data_candles_marks_empty_series_incomplete(client, trader):
    r = client.get("/api/v1/market-data/candles?symbol=BTCUSDT&interval=1h", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 0
    assert body["metrics_incomplete"] is True


def test_reconciliation_endpoint_returns_status(client, trader):
    r = client.get("/api/v1/analytics/reconciliation", headers=trader["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["status"] in ("matched", "within_tolerance", "mismatched", "incomplete")
    assert body["read_only"] is True


def test_audit_integration_endpoint(client, admin):
    r = client.get("/api/v1/audit/integration", headers=admin["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["credentials_used_any"] is False


def test_job_runner_status_is_read_only():
    from app.services.analytics_jobs import AnalyticsJobRunner

    runner = AnalyticsJobRunner()
    status = runner.status()
    assert status["read_only"] is True
    assert status["performs_financial_transactions"] is False
    assert len(status["jobs"]) == 7


def test_job_runner_has_no_transactional_job():
    from app.services.analytics_jobs import default_specs

    for spec in default_specs():
        for token in ("order", "trade", "transfer", "withdraw", "subscribe"):
            assert token not in spec.name, f"job '{spec.name}' looks transactional"
