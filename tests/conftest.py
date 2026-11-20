"""Shared harness for the Open Trade QA suite.

Design notes
------------
* Environment is pinned BEFORE any ``app.*`` import, because ``app.config``
  builds a module-level ``settings`` singleton and ``app.db`` builds the engine
  at import time. Getting this wrong silently points tests at the developer's
  ``open_trade.db``.
* Every test gets a fresh SQLite file + a fresh state dir, so restart-recovery
  and persistence tests cannot leak into each other.
* The market data service is replaced with a deterministic fake. The suite must
  never depend on Binance being reachable (it is geo-blocked in CI).
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# --- pin the environment before importing the app -------------------------
_TMP_ROOT = Path(tempfile.mkdtemp(prefix="open-trade-qa-"))
os.environ.setdefault("OPEN_TRADE_ENVIRONMENT", "test")
os.environ["OPEN_TRADE_DATABASE_URL"] = f"sqlite+pysqlite:///{_TMP_ROOT / 'qa.db'}"
os.environ["OPEN_TRADE_STATE_DIR"] = str(_TMP_ROOT / "state")
os.environ["OPEN_TRADE_SCHEDULER_ENABLED"] = "false"
# The read-only ingestion/analytics jobs must not run during tests: they would
# call the live public endpoint and contend for the SQLite file. Their logic is
# covered directly by unit tests instead.
os.environ["OPEN_TRADE_ANALYTICS_JOBS_ENABLED"] = "false"
os.environ["OPEN_TRADE_MARKET_ENABLE_WS"] = "false"
# The FX reference is live by default, which means the suite would quote a real
# vendor and its assertions would drift with the market (500 PHP / 58.50 = 8.55
# became 7.86 the moment the rate moved). Pin the static provider so the
# arithmetic in the contract tests is deterministic.
os.environ["OPEN_TRADE_FX_PROVIDER"] = "static"
os.environ["OPEN_TRADE_FX_PHP_PER_USDT"] = "58.50"
os.environ["OPEN_TRADE_JWT_SECRET"] = "qa-test-secret-not-a-production-value"
os.environ["OPEN_TRADE_LOG_LEVEL"] = "WARNING"
# The auth limiter allows 10 attempts/minute per client. The suite registers and
# logs in far more often than that from a single test client, so leaving it on
# makes the whole run fail with 429s that have nothing to do with the code under
# test. Rate limiting itself is covered by its own unit tests.
os.environ["OPEN_TRADE_RATE_LIMIT_ENABLED"] = "false"


# ---------------------------------------------------------------------------
# Fake market data
# ---------------------------------------------------------------------------


class FakeMarket:
    """Deterministic stand-in for ``MarketDataService``.

    ``prices`` is mutable so a test can simulate a missing price by deleting a
    symbol, and ``fail`` makes every read raise ``MarketDataUnavailable``.
    """

    def __init__(self) -> None:
        self.prices: dict[str, float] = {
            "BTCUSDT": 65000.0,
            "ETHUSDT": 3200.0,
            "SOLUSDT": 150.0,
        }
        self.fail = False
        self.calls: list[tuple[str, str]] = []

    async def get_price(self, symbol: str) -> float:
        from open_trade_market_data import MarketDataUnavailable

        self.calls.append(("price", symbol))
        if self.fail:
            raise MarketDataUnavailable(f"no price for {symbol}")
        if symbol.upper() not in self.prices:
            raise MarketDataUnavailable(f"no price for {symbol}")
        return self.prices[symbol.upper()]

    async def get_candles(self, symbol: str, interval: str = "1h", *, limit: int = 300, **kw):
        from open_trade_market_data import MarketDataUnavailable
        from open_trade_market_data.models import Candle
        from datetime import datetime, timedelta, timezone

        self.calls.append(("candles", symbol))
        if self.fail:
            raise MarketDataUnavailable(f"no candles for {symbol}")
        base = self.prices.get(symbol.upper(), 100.0)
        now = datetime.now(timezone.utc)
        out = []
        for i in range(limit):
            # A gentle uptrend so the deterministic reasoner has a real signal.
            close = base * (1 + 0.0008 * (limit - i))
            out.append(
                Candle(
                    symbol=symbol.upper(),
                    interval=interval,
                    open_time=now - timedelta(hours=limit - i),
                    open=close * 0.999,
                    high=close * 1.001,
                    low=close * 0.998,
                    close=close,
                    volume=10.0,
                    close_time=now - timedelta(hours=limit - i - 1),
                    quote_volume=close * 10,
                    trades=5,
                    is_closed=True,
                    source="fake",
                )
            )
        return out

    async def get_tickers(self, symbols=None):
        from open_trade_market_data.models import Ticker

        wanted = [s.upper() for s in (symbols or list(self.prices))]
        out = []
        for s in wanted:
            p = self.prices.get(s, 100.0)
            out.append(
                Ticker(
                    symbol=s,
                    last_price=p,
                    price_change=0.0,
                    price_change_percent=0.0,
                    high_24h=p,
                    low_24h=p,
                    volume_24h=1.0,
                    quote_volume_24h=p,
                    source="fake",
                )
            )
        return out

    async def get_order_book(self, symbol: str):
        from open_trade_market_data.models import OrderBookTop

        p = self.prices.get(symbol.upper(), 100.0)
        return OrderBookTop(
            symbol=symbol.upper(),
            best_bid=p * 0.9995,
            best_ask=p * 1.0005,
            bid_qty=1.0,
            ask_qty=1.0,
            source="fake",
        )

    def quality_report(self, symbol: str, interval: str):
        return None

    def snapshot(self):
        return {"status": self.status().to_dict(), "tickers": [], "server_time": None}

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    def status(self):
        from open_trade_market_data.models import DegradationLevel, FeedStatus

        return FeedStatus(
            level=DegradationLevel.LIVE if not self.fail else DegradationLevel.OFFLINE,
            rest_healthy=not self.fail,
            ws_connected=False,
            last_tick_at=None,
            last_rest_at=None,
            reconnect_attempts=0,
            rate_limit_remaining=1000,
            consecutive_failures=0 if not self.fail else 5,
            message="fake feed",
        )


@pytest.fixture(scope="session")
def app_module():
    from app.main import app

    return app


@pytest.fixture()
def db_engine():
    """Fresh schema per test, on the shared engine."""
    from app.db import Base, engine
    from app import models  # noqa: F401 - register mappers

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def fake_market(monkeypatch):
    import app.services as services

    fake = FakeMarket()
    monkeypatch.setattr(services, "_market", fake)
    return fake


@pytest.fixture()
def client(db_engine, fake_market):
    from fastapi.testclient import TestClient

    from app.main import app

    # Bypass lifespan: it would start the real market feed and scheduler.
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture()
def state_dir(tmp_path, monkeypatch):
    """Point the simulation state dir at a per-test temp directory."""
    from app.config import settings

    d = tmp_path / "state"
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "state_dir", d)
    return d


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------


def register(client, email: str = "qa@example.com", password: str = "correct-horse-9", **kw):
    payload = {"email": email, "password": password, **kw}
    r = client.post("/api/v1/auth/register", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def trader(client, state_dir):
    # The credentials are returned alongside the token so a test can log in as
    # this same account instead of guessing what register() used.
    email, password = "qa@example.com", "correct-horse-9"
    data = register(client, email, password)
    return {
        "token": data["access_token"],
        "user": data["user"],
        "headers": auth_headers(data["access_token"]),
        "email": email,
        "password": password,
    }


@pytest.fixture()
def viewer(client, state_dir):
    """A viewer-role user, created directly in the DB (registration always makes traders)."""
    from app.db import SessionLocal
    from app.models import User
    from app.security import create_access_token, hash_password

    db = SessionLocal()
    try:
        u = User(
            email="viewer@example.com",
            display_name="Viewer",
            password_hash=hash_password("viewer-pass-123"),
            role="viewer",
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        token, _ = create_access_token(u)
        return {"token": token, "user": {"id": u.id, "role": "viewer"}, "headers": auth_headers(token)}
    finally:
        db.close()


@pytest.fixture()
def admin(client, state_dir):
    from app.db import SessionLocal
    from app.models import User
    from app.security import create_access_token, hash_password

    db = SessionLocal()
    try:
        u = User(
            email="admin@example.com",
            display_name="Admin",
            password_hash=hash_password("admin-pass-123"),
            role="admin",
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        token, _ = create_access_token(u)
        return {"token": token, "user": {"id": u.id, "role": "admin"}, "headers": auth_headers(token)}
    finally:
        db.close()
