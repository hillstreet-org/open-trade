import asyncio
import hashlib
import hmac
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.binance_spot_orders import BinanceSpotOrders


def test_signed_limit_order_and_recovery_lookup():
    orders = BinanceSpotOrders("test-key", "test-secret")
    transport = AsyncMock()
    response = MagicMock()
    response.json.return_value = {"orderId": 123}
    transport.request.return_value = response

    async def exercise():
        for validate, path in [(True, "/api/v3/order/test"), (False, "/api/v3/order")]:
            result = await orders.limit_order(
                "BTCUSDT", "BUY", Decimal("0.01"), Decimal("100"),
                "intent-1", validate_only=validate,
            )
            assert result["orderId"] == 123
            method, target = transport.request.await_args.args
            route, query = target.split("?")
            unsigned, signature = query.rsplit("&signature=", 1)
            expected = hmac.new(b"test-secret", unsigned.encode(), hashlib.sha256).hexdigest()
            assert (method, route, signature) == ("POST", path, expected)
            assert "newClientOrderId=intent-1" in unsigned.split("&")
            assert transport.request.await_args.kwargs["headers"]["X-MBX-APIKEY"] == "test-key"

        await orders.lookup("BTCUSDT", "intent-1")
        method, target = transport.request.await_args.args
        assert method == "GET"
        assert "origClientOrderId=intent-1" in target

    with patch("app.services.binance_spot_orders.httpx.AsyncClient") as factory:
        factory.return_value.__aenter__.return_value = transport
        asyncio.run(exercise())
