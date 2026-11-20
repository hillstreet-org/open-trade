"""External market-data providers must be real, or honestly absent.

CoinMarketCap and CoinGecko are wired in as read-only price sources. The rules
these tests pin:

* an unconfigured provider reports ``configured: false`` - it never invents a
  price;
* a configured provider is actually called, and a failure is a failure (409 for
  "no key", 502 for "the call failed"), never an empty list dressed up as data;
* every quote carries its source and timestamp;
* nothing here can place an order or move funds - these are public price
  endpoints and the module sends no signed or account-scoped request.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.config import settings
from app.services import market_providers


def _run(coro):
    return asyncio.run(coro)


def _mock(monkeypatch, handler):
    real = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(market_providers.httpx, "AsyncClient", factory)


@pytest.fixture(autouse=True)
def _no_keys(monkeypatch):
    monkeypatch.setattr(settings, "coinmarketcap_api_key", None)
    monkeypatch.setattr(settings, "coingecko_api_key", None)


def test_unconfigured_providers_are_reported_not_faked():
    status = _run(market_providers.provider_status())
    assert status["coinmarketcap"]["configured"] is False
    assert status["coingecko"]["configured"] is False
    assert status["coinmarketcap"]["ok"] is False


def test_cmc_without_key_raises():
    with pytest.raises(market_providers.ProviderError) as exc:
        _run(market_providers.fetch_coinmarketcap())
    assert "not configured" in str(exc.value)


def test_coingecko_without_key_raises():
    with pytest.raises(market_providers.ProviderError) as exc:
        _run(market_providers.fetch_coingecko())
    assert "not configured" in str(exc.value)


def test_cmc_parses_a_real_shaped_payload(monkeypatch):
    monkeypatch.setattr(settings, "coinmarketcap_api_key", "cmc-test")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-CMC_PRO_API_KEY"] == "cmc-test"
        assert "quotes/latest" in str(request.url)
        return httpx.Response(
            200,
            json={
                "data": {
                    "BTC": {
                        "symbol": "BTC",
                        "quote": {"USD": {"price": 61998.29, "percent_change_24h": -2.51}},
                    }
                }
            },
        )

    _mock(monkeypatch, handler)
    quotes = _run(market_providers.fetch_coinmarketcap(["BTCUSDT"]))

    assert len(quotes) == 1
    assert quotes[0].symbol == "BTCUSDT"
    assert str(quotes[0].price_usd) == "61998.29"
    assert quotes[0].source == "coinmarketcap"
    assert quotes[0].observed_at is not None


def test_coingecko_parses_a_real_shaped_payload(monkeypatch):
    monkeypatch.setattr(settings, "coingecko_api_key", "cg-test")

    def handler(request: httpx.Request) -> httpx.Response:
        assert "x_cg_demo_api_key=cg-test" in str(request.url)
        return httpx.Response(200, json={"bitcoin": {"usd": 61971, "usd_24h_change": -2.4}})

    _mock(monkeypatch, handler)
    quotes = _run(market_providers.fetch_coingecko(["BTCUSDT"]))

    assert len(quotes) == 1
    assert str(quotes[0].price_usd) == "61971"
    assert quotes[0].source == "coingecko"


def test_http_error_is_raised_not_swallowed(monkeypatch):
    monkeypatch.setattr(settings, "coinmarketcap_api_key", "cmc-test")
    _mock(monkeypatch, lambda request: httpx.Response(401, json={"error": "bad key"}))

    with pytest.raises(market_providers.ProviderError) as exc:
        _run(market_providers.fetch_coinmarketcap())
    assert "401" in str(exc.value)


def test_malformed_body_is_an_error(monkeypatch):
    monkeypatch.setattr(settings, "coingecko_api_key", "cg-test")
    _mock(monkeypatch, lambda request: httpx.Response(200, json=["not", "a", "dict"]))

    with pytest.raises(market_providers.ProviderError):
        _run(market_providers.fetch_coingecko())


def test_status_calls_a_configured_provider_for_real(monkeypatch):
    monkeypatch.setattr(settings, "coinmarketcap_api_key", "cmc-test")
    _mock(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json={"data": {"BTC": {"quote": {"USD": {"price": 62000}}}}},
        ),
    )

    status = _run(market_providers.provider_status())
    assert status["coinmarketcap"]["configured"] is True
    assert status["coinmarketcap"]["ok"] is True
    assert status["coinmarketcap"]["sample"]["symbol"] == "BTCUSDT"


def test_no_order_or_transfer_path_exists():
    """Structural check: the module only ever issues GETs to price endpoints.

    Comments and docstrings are stripped first - this asserts about the code,
    not about the prose that explains the boundary.
    """
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(market_providers))
    # Drop every docstring so the boundary prose cannot satisfy or break this.
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                if isinstance(body[0].value.value, str):
                    node.body = body[1:] or [ast.Pass()]

    code = ast.unparse(tree)
    for forbidden in ("place_order", "withdraw", "transfer", "signature", "api_secret"):
        assert forbidden not in code, f"{forbidden} must not appear in a price provider"
    assert ".post(" not in code
    assert ".get(" in code
