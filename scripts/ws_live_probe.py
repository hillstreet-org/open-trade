#!/usr/bin/env python3
"""Live websocket probe against the public Binance market-data stream.

Runs a real session against ``wss://data-stream.binance.vision`` using the
production ``PublicMarketStream`` client, records connection outcome, message
count, first/last payload, latency and any error, and writes JSON evidence.

Read-only: public market data only, no API key, no account stream.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "market_data" / "src"))

from open_trade_market_data.public_api import PUBLIC_WS_BASE, PublicMarketStream  # noqa: E402

SYMBOLS = ("BTCUSDT",)
DURATION_SECONDS = 45


async def main() -> int:
    evidence: dict = {
        "probe": "binance-public-websocket",
        "url": f"{PUBLIC_WS_BASE}?streams=btcusdt@kline_1m",
        "symbols": list(SYMBOLS),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "duration_seconds": DURATION_SECONDS,
        "connected": False,
        "messages_received": 0,
        "first_payload": None,
        "last_payload": None,
        "latency_ms": None,
        "errors": [],
        "read_only": True,
        "api_key_used": False,
    }

    first_at: float | None = None
    last_at: float | None = None
    connect_at: float | None = None
    first_event_time: int | None = None

    def on_ticker(payload: dict) -> None:
        nonlocal first_at, last_at, first_event_time
        now = time.monotonic()
        if first_at is None:
            first_at = now
            first_event_time = payload.get("event_time") or payload.get("E")
            evidence["first_payload"] = payload
            if first_event_time:
                evidence["latency_ms"] = round(
                    (datetime.now(timezone.utc).timestamp() * 1000) - first_event_time, 1
                )
        last_at = now
        evidence["last_payload"] = payload
        evidence["messages_received"] += 1

    def on_candle(payload: dict) -> None:
        nonlocal first_at, last_at, first_event_time
        now = time.monotonic()
        if first_at is None:
            first_at = now
            first_event_time = payload.get("event_time") or payload.get("E")
            evidence["first_payload"] = payload
            if first_event_time:
                evidence["latency_ms"] = round(
                    (datetime.now(timezone.utc).timestamp() * 1000) - first_event_time, 1
                )
        last_at = now
        evidence["last_payload"] = payload
        evidence["messages_received"] += 1

    stream = PublicMarketStream(
        SYMBOLS,
        on_ticker=on_ticker,
        on_candle=on_candle,
        stale_after=30.0,
    )

    connect_at = time.monotonic()
    await stream.start()

    deadline = time.monotonic() + DURATION_SECONDS
    while time.monotonic() < deadline:
        await asyncio.sleep(0.5)
        if stream.connected and not evidence["connected"]:
            evidence["connected"] = True
            evidence["connect_latency_ms"] = round((time.monotonic() - connect_at) * 1000, 1)
        if evidence["messages_received"] >= 5 and first_at is not None:
            # Enough evidence; keep a short tail to measure steady-state latency.
            if time.monotonic() - first_at > 8:
                break

    evidence["connected_before_stop"] = stream.connected
    await stream.stop()

    evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
    evidence["stream_connected_flag_after_stop"] = stream.connected
    evidence["reconnect_attempts"] = stream.reconnect_attempts
    evidence["dropped_frames"] = stream.dropped
    evidence["last_message_at"] = stream.last_message_at.isoformat() if stream.last_message_at else None

    if first_at is not None and last_at is not None:
        evidence["session_span_seconds"] = round(last_at - first_at, 2)
        if evidence["messages_received"] > 1:
            evidence["mean_inter_message_ms"] = round(
                (last_at - first_at) / (evidence["messages_received"] - 1) * 1000, 1
            )

    evidence["ok"] = bool(evidence["connected"] and evidence["messages_received"] > 0)

    out = Path(__file__).resolve().parents[1] / "reports" / "ws_live_evidence.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(evidence, indent=2, default=str))
    print(json.dumps({k: v for k, v in evidence.items() if k not in ("first_payload", "last_payload")}, indent=2))
    print("first_payload:", json.dumps(evidence["first_payload"], default=str)[:400])
    print("last_payload:", json.dumps(evidence["last_payload"], default=str)[:400])
    return 0 if evidence["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
