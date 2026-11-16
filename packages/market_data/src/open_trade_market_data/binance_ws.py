"""Binance public WebSocket client.

One combined stream carries 24h tickers and 1m klines for every tracked symbol.
The client is deliberately dumb: it reconnects forever with exponential backoff
and jitter, reports staleness, and hands normalized events to a callback. All
policy (degradation, caching) lives in ``MarketDataService``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any

import websockets
from websockets.exceptions import ConnectionClosed

from .config import MarketConfig
from .models import Candle, Ticker
from .normalization import normalize_kline, normalize_ticker

logger = logging.getLogger(__name__)

TickerHandler = Callable[[Ticker], Awaitable[None] | None]
CandleHandler = Callable[[Candle], Awaitable[None] | None]


class BinanceWebSocket:
    """Reconnecting combined-stream client for public market data."""

    def __init__(
        self,
        config: MarketConfig | None = None,
        *,
        on_ticker: TickerHandler | None = None,
        on_candle: CandleHandler | None = None,
    ) -> None:
        self.config = config or MarketConfig()
        self.on_ticker = on_ticker
        self.on_candle = on_candle
        self.connected = False
        self.reconnect_attempts = 0
        self.last_message_at: float | None = None
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    # -- lifecycle ---------------------------------------------------------

    def stream_url(self) -> str:
        streams: list[str] = []
        for symbol in self.config.symbols:
            s = symbol.lower()
            streams.append(f"{s}@ticker")
            streams.append(f"{s}@kline_1m")
        return f"{self.config.ws_base_url}?streams={'/'.join(streams)}"

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._run_forever(), name="binance-ws")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self.connected = False

    @property
    def is_stale(self) -> bool:
        if self.last_message_at is None:
            return True
        return (time.monotonic() - self.last_message_at) > self.config.ws_stale_after_seconds

    # -- internals ---------------------------------------------------------

    async def _run_forever(self) -> None:
        while not self._stop.is_set():
            try:
                await self._connect_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reconnect on anything
                logger.warning("binance ws error: %s", exc)
            finally:
                self.connected = False
            if self._stop.is_set():
                break
            await self._backoff()

    async def _backoff(self) -> None:
        self.reconnect_attempts += 1
        delay = min(
            self.config.ws_reconnect_max_seconds,
            self.config.ws_reconnect_base_seconds * (2 ** min(self.reconnect_attempts, 6)),
        )
        delay *= 0.5 + random.random()
        logger.info("binance ws reconnecting in %.1fs (attempt %d)", delay, self.reconnect_attempts)
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=delay)

    async def _connect_once(self) -> None:
        url = self.stream_url()
        async with websockets.connect(
            url,
            ping_interval=self.config.ws_ping_interval_seconds,
            ping_timeout=self.config.ws_ping_interval_seconds,
            close_timeout=5,
            max_queue=1024,
        ) as ws:
            self.connected = True
            self.reconnect_attempts = 0
            logger.info("binance ws connected: %d streams", len(self.config.symbols) * 2)
            while not self._stop.is_set():
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=self.config.ws_stale_after_seconds)
                except asyncio.TimeoutError:
                    # No data within the staleness window: force a reconnect.
                    logger.warning("binance ws silent for %.0fs, reconnecting", self.config.ws_stale_after_seconds)
                    return
                self.last_message_at = time.monotonic()
                await self._dispatch(raw)

    async def _dispatch(self, raw: str | bytes) -> None:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            logger.debug("dropping non-JSON ws frame")
            return
        data = payload.get("data", payload)
        event = data.get("e")
        try:
            if event == "24hrTicker":
                ticker = normalize_ticker(data, source="binance-ws")
                await _maybe_await(self.on_ticker, ticker)
            elif event == "kline":
                k = data["k"]
                row = [
                    k["t"], k["o"], k["h"], k["l"], k["c"], k["v"],
                    k["T"], k.get("q", 0), k.get("n", 0),
                ]
                candle = normalize_kline(row, data["s"], k["i"], source="binance-ws")
                candle.is_closed = bool(k.get("x", False))
                await _maybe_await(self.on_candle, candle)
        except (KeyError, ValueError) as exc:
            logger.debug("dropping malformed ws event %s: %s", event, exc)


async def _maybe_await(handler: Callable[[Any], Awaitable[None] | None] | None, value: Any) -> None:
    if handler is None:
        return
    result = handler(value)
    if asyncio.iscoroutine(result):
        await result
