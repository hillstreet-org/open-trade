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
