"""Regression: the router's _MarketView must satisfy the auto-trade contract.

`run_cycle_for_user` calls `get_candles(symbol, interval, limit=...)` and
`get_price(symbol)`. The scheduler wraps the market service with an adapter
that has both, but the agent router handed the cycle a narrow _MarketView
with only `price()`/`closes()` — every manual cycle failed with
"'_MarketView' object has no attribute 'get_candles'" and placed no orders.
"""

import asyncio
from types import SimpleNamespace

from app.routers import agent as agent_router


class _FakeMarket:
    async def get_price(self, symbol):
        return "100.5"

    async def get_candles(self, symbol, interval="1h", limit=48):
        return [SimpleNamespace(close=100.0, is_closed=True)]


def test_market_view_delegates_get_candles_and_get_price(monkeypatch):
    fake = _FakeMarket()
    monkeypatch.setattr(agent_router, "market_service", lambda: fake)
    view = agent_router._MarketView()
    candles = asyncio.run(view.get_candles("BTCUSDT", "1h", limit=48))
    assert [c.close for c in candles] == [100.0]
    assert asyncio.run(view.get_price("BTCUSDT")) == "100.5"
    assert asyncio.run(view.price("BTCUSDT")).__class__.__name__ == "Decimal"
