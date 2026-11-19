"""Signed Binance Spot limit order requests. Callers own durable intent and reconciliation."""

import hashlib
import hmac
import re
import time
from decimal import Decimal
from urllib.parse import urlencode

import httpx


class BinanceSpotOrders:
    def __init__(self, api_key: str, api_secret: str):
        if not api_key or not api_secret:
            raise ValueError("Binance credentials required")
        self._key = api_key
        self._secret = api_secret.encode()

    async def _request(self, method: str, path: str, params: dict):
        query = urlencode({**params, "recvWindow": 5000, "timestamp": time.time_ns() // 1000000})
        signature = hmac.new(self._secret, query.encode(), hashlib.sha256).hexdigest()
        async with httpx.AsyncClient(base_url="https://api.binance.com", timeout=10) as client:
            response = await client.request(
                method, f"{path}?{query}&signature={signature}", headers={"X-MBX-APIKEY": self._key}
            )
        response.raise_for_status()
        return response.json()

    async def limit_order(self, symbol: str, side: str, quantity: Decimal, price: Decimal,
                          client_id: str, *, validate_only: bool):
        if side not in {"BUY", "SELL"} or not re.fullmatch(r"[A-Z0-9]{2,32}", symbol):
            raise ValueError("Invalid spot side or symbol")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,36}", client_id):
            raise ValueError("Invalid client order ID")
        if any(not n.is_finite() or n <= 0 for n in (quantity, price)):
            raise ValueError("Quantity and price must be finite and positive")
        if type(validate_only) is not bool:
            raise ValueError("Explicit execution mode required")
        params = {"symbol": symbol, "side": side, "type": "LIMIT", "timeInForce": "GTC",
                  "quantity": format(quantity, "f"), "price": format(price, "f"),
                  "newClientOrderId": client_id}
        path = "/api/v3/order/test" if validate_only else "/api/v3/order"
        return await self._request("POST", path, params)

    async def lookup(self, symbol: str, client_id: str):
        return await self._request("GET", "/api/v3/order",
                                   {"symbol": symbol, "origClientOrderId": client_id})
