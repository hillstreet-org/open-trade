from decimal import Decimal

import pytest

from open_trade_simulation import FXConverter, StaticFXProvider
from open_trade_simulation.money import D


@pytest.mark.asyncio
async def test_php_to_usdt():
    conv = FXConverter(StaticFXProvider(php_per_usdt=D("50")))
    quote = await conv.php_to_usdt(D("500"))
    assert quote.amount == D("10.00")
    assert quote.from_currency == "PHP"
    assert quote.to_currency == "USDT"
    assert quote.rate.observed_at is not None


@pytest.mark.asyncio
async def test_usdt_to_php():
    conv = FXConverter(StaticFXProvider(php_per_usdt=D("58.50")))
    quote = await conv.usdt_to_php(D("10"))
    assert quote.amount == D("585.00")


@pytest.mark.asyncio
async def test_rate_carries_timestamp_and_live_flag():
    conv = FXConverter(StaticFXProvider())
    rate = await conv.rate()
    assert rate.observed_at is not None
    assert rate.is_live is False
    assert "Indicative" in rate.note


@pytest.mark.asyncio
async def test_rate_is_cached():
    conv = FXConverter(StaticFXProvider())
    a = await conv.rate()
    b = await conv.rate()
    assert a is b


@pytest.mark.asyncio
async def test_provider_failure_falls_back():
    class Broken:
        async def get_rate(self):
            raise RuntimeError("down")

    conv = FXConverter(Broken())
    rate = await conv.rate()
    assert rate.php_per_usdt > D("0")
    assert rate.source == "fallback-constant"


# --- live provider -----------------------------------------------------------
# These tests use a fake HTTP client: they assert the *parsing and provenance*
# behaviour without touching the network, so CI never depends on a vendor.


class _Resp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"http {self.status_code}")

    def json(self):
        return self._payload


class _FakeHTTP:
    """Records the calls it receives and answers from a scripted mapping."""

    def __init__(self, post=None, get=None):
        self._post = post
        self._get = get
        self.calls: list[tuple[str, str]] = []

    async def post(self, url, json=None, headers=None):
        self.calls.append(("POST", url))
        if isinstance(self._post, Exception):
            raise self._post
        return _Resp(self._post)

    async def get(self, url, headers=None):
        self.calls.append(("GET", url))
        if isinstance(self._get, Exception):
            raise self._get
        return _Resp(self._get)


def _p2p_payload(prices):
    return {"code": "000000", "data": [{"adv": {"price": str(p)}} for p in prices]}


@pytest.mark.asyncio
async def test_live_provider_uses_p2p_median():
    from open_trade_simulation import LiveFXProvider

    http = _FakeHTTP(post=_p2p_payload(["63.60", "63.50", "63.55", "63.40", "63.65"]))
    rate = await LiveFXProvider(http=http).get_rate()

    assert rate.is_live is True
    assert rate.source == "binance-p2p-usdt-php"
    # median of the five quotes, not the first and not the mean
    assert rate.php_per_usdt == D("63.55")
    assert rate.observed_at is not None
    # the fiat fallback must not have been called
    assert [c[0] for c in http.calls] == ["POST"]


@pytest.mark.asyncio
async def test_live_provider_falls_back_to_fiat_when_p2p_dies():
    from open_trade_simulation import LiveFXProvider

    http = _FakeHTTP(post=RuntimeError("p2p down"), get={"result": "success", "rates": {"PHP": 63.9}})
    rate = await LiveFXProvider(http=http).get_rate()

    assert rate.is_live is True
    assert rate.source == "open.er-api-usd-php"
    assert rate.php_per_usdt == D("63.9")
    assert [c[0] for c in http.calls] == ["POST", "GET"]


@pytest.mark.asyncio
async def test_live_provider_ignores_junk_quotes():
    from open_trade_simulation import LiveFXProvider

    # zeros, blanks and non-numerics must never become the rate
    http = _FakeHTTP(
        post={"data": [{"adv": {"price": "0"}}, {"adv": {"price": ""}}, {"adv": {"price": "abc"}}, {"adv": {}}]},
        get={"result": "success", "rates": {"PHP": 63.1}},
    )
    rate = await LiveFXProvider(http=http).get_rate()
    assert rate.source == "open.er-api-usd-php"
    assert rate.php_per_usdt == D("63.1")


@pytest.mark.asyncio
async def test_live_provider_raises_when_every_source_fails():
    from open_trade_simulation import LiveFXProvider

    http = _FakeHTTP(post=RuntimeError("down"), get=RuntimeError("down too"))
    with pytest.raises(RuntimeError, match="no live FX source answered"):
        await LiveFXProvider(http=http).get_rate()


@pytest.mark.asyncio
async def test_converter_keeps_true_timestamp_after_failed_refresh():
    """A failed refresh must not re-stamp the old rate as fresh."""

    class Flaky:
        def __init__(self):
            self.calls = 0

        async def get_rate(self):
            self.calls += 1
            if self.calls == 1:
                return FXRate(php_per_usdt=D("63.5"), observed_at=utcnow(), source="binance-p2p-usdt-php", is_live=True)
            raise RuntimeError("vendor down")

    from open_trade_simulation.fx import FXRate, utcnow

    conv = FXConverter(Flaky(), max_age_seconds=0.0)
    first = await conv.rate()
    stamp = first.observed_at
    second = await conv.rate(force=True)

    assert second.php_per_usdt == D("63.5")
    assert second.observed_at == stamp  # unchanged, not "now"
    assert second.is_live is True


@pytest.mark.asyncio
async def test_status_reports_staleness():
    conv = FXConverter(StaticFXProvider(), max_age_seconds=0.0)
    await conv.rate()
    status = conv.status()
    assert status["stale"] is True
    assert status["is_live"] is False
    assert status["source"] == "static-reference"
    assert status["age_seconds"] is not None
