"""Shared harness for the Open Trade API tests.

Environment is pinned BEFORE any ``app.*`` import, because ``app.config`` builds
a module-level ``settings`` singleton and ``app.db`` builds the engine at import
time. Getting this wrong silently points tests at a developer's ``open_trade.db``.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_TMP_ROOT = Path(tempfile.mkdtemp(prefix="open-trade-api-tests-"))
os.environ.setdefault("OPEN_TRADE_ENVIRONMENT", "test")
os.environ["OPEN_TRADE_DATABASE_URL"] = f"sqlite+pysqlite:///{_TMP_ROOT / 'test.db'}"
os.environ["OPEN_TRADE_STATE_DIR"] = str(_TMP_ROOT / "state")
os.environ["OPEN_TRADE_SCHEDULER_ENABLED"] = "false"
os.environ["OPEN_TRADE_ANALYTICS_JOBS_ENABLED"] = "false"
os.environ["OPEN_TRADE_RATE_LIMIT_ENABLED"] = "false"
os.environ["OPEN_TRADE_MARKET_ENABLE_WS"] = "false"
os.environ["OPEN_TRADE_JWT_SECRET"] = "test-secret-not-a-production-value-0123456789"
os.environ["OPEN_TRADE_LOG_LEVEL"] = "WARNING"
# Pin the FX provider: the deployed default is a live public quote, but a test
# suite must never depend on a vendor being reachable (or on its latency).
os.environ["OPEN_TRADE_FX_PROVIDER"] = "static"
os.environ["OPEN_TRADE_FX_REFRESH_INTERVAL_SECONDS"] = "0"
# The login-time second factor is off by default in production (the owner has
# not enrolled an authenticator yet). The suite turns it on so the whole
# challenge path -- enrollment, /mfa/verify, recovery codes, the admin lockout
# guard -- stays under test. Tests that assert the default switch it back off
# with the ``challenge_disabled`` fixture.
os.environ["OPEN_TRADE_MFA_LOGIN_CHALLENGE_ENABLED"] = "true"


class FakeMarket:
    """Deterministic stand-in for ``MarketDataService``.

    ``fail`` makes every read raise ``MarketDataUnavailable``, which is how the
    503 no-price guard is exercised.
    """

    def __init__(self) -> None:
        self.prices: dict[str, float] = {
            "BTCUSDT": 65000.0,
            "ETHUSDT": 3200.0,
            "SOLUSDT": 150.0,
        }
        self.fail = False

    async def get_price(self, symbol: str) -> float:
        from open_trade_market_data import MarketDataUnavailable

        if self.fail or symbol.upper() not in self.prices:
            raise MarketDataUnavailable(f"no price for {symbol}")
        return self.prices[symbol.upper()]

    async def get_candles(self, symbol: str, interval: str = "1h", *, limit: int = 300, **kw):
        from datetime import datetime, timedelta, timezone

        from open_trade_market_data import MarketDataUnavailable
        from open_trade_market_data.models import Candle

        if self.fail:
            raise MarketDataUnavailable(f"no candles for {symbol}")
        base = self.prices.get(symbol.upper(), 100.0)
        now = datetime.now(timezone.utc)
        out = []
        for i in range(limit):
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
        return [
            Ticker(
                symbol=s,
                last_price=self.prices.get(s, 100.0),
                price_change=0.0,
                price_change_percent=0.0,
                high_24h=self.prices.get(s, 100.0),
                low_24h=self.prices.get(s, 100.0),
                volume_24h=1.0,
                quote_volume_24h=self.prices.get(s, 100.0),
                source="fake",
            )
            for s in wanted
        ]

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


@pytest.fixture()
def db_engine():
    from app import models  # noqa: F401 - register mappers
    from app.db import Base, engine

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

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture()
def state_dir(tmp_path, monkeypatch):
    from app.config import settings

    d = tmp_path / "state"
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "state_dir", d)
    return d


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def trader(client, state_dir):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "trader@example.com", "password": "correct-horse-9"},
    )
    assert r.status_code == 201, r.text
    data = r.json()
    return {"token": data["access_token"], "user": data["user"], "headers": _auth_headers(data["access_token"])}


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
        return {"token": token, "user": {"id": u.id, "role": "admin"}, "headers": _auth_headers(token)}
    finally:
        db.close()
