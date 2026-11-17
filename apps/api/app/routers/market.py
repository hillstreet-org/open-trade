"""Market data routes: overview, candles, order book, quality."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from open_trade_market_data import MarketDataUnavailable, SUPPORTED_INTERVALS

from ..config import settings
from ..schemas import CandleOut, FeedStatusOut, MarketOverviewOut, QualityOut, TickerOut
from ..security import require_permission
from ..services import fx_converter, market_service

router = APIRouter(prefix="/market", tags=["market"])


def _display(symbol: str) -> str:
    from open_trade_market_data.config import SYMBOL_DISPLAY

    return SYMBOL_DISPLAY.get(symbol, symbol)


@router.get("/overview", response_model=MarketOverviewOut)
async def overview(user=Depends(require_permission("market:read"))) -> MarketOverviewOut:
    svc = market_service()
    try:
        tickers = await svc.get_tickers()
    except MarketDataUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    fx = await fx_converter().rate()
    return MarketOverviewOut(
        tickers=[
            TickerOut(
                symbol=t.symbol,
                display_symbol=_display(t.symbol),
                last_price=str(t.last_price),
                price_change=str(t.price_change),
                price_change_percent=str(t.price_change_percent),
                high_24h=str(t.high_24h),
                low_24h=str(t.low_24h),
                volume_24h=str(t.volume_24h),
                quote_volume_24h=str(t.quote_volume_24h),
                source=t.source,
                received_at=t.received_at,
            )
            for t in tickers
        ],
        status=FeedStatusOut(**svc.status().to_dict()),
        fx=fx.to_dict(),
        server_time=datetime.now(timezone.utc),
    )


@router.get("/status", response_model=FeedStatusOut)
async def status(user=Depends(require_permission("market:read"))) -> FeedStatusOut:
    return FeedStatusOut(**market_service().status().to_dict())


@router.get("/fx")
async def fx_status(
    force: bool = Query(default=False, description="Re-quote now instead of serving the cache"),
    user=Depends(require_permission("market:read")),
) -> dict:
    """The PHP/USDT reference rate, its source and its true age.

    ``force=true`` re-quotes immediately instead of serving the cached rate, so
    the UI can offer a manual refresh without waiting for the background tick.
    """
    converter = fx_converter()
    rate = await converter.rate(force=force)
    payload = rate.to_dict()
    payload["age_seconds"] = round(converter.age_seconds() or 0.0, 1)
    payload["stale"] = (converter.age_seconds() or 0.0) > converter.max_age_seconds
    payload["refresh_interval_seconds"] = settings.fx_refresh_interval_seconds
    payload["server_time"] = datetime.now(timezone.utc).isoformat()
    return payload


@router.get("/candles", response_model=list[CandleOut])
async def candles(
    symbol: str = Query(default="BTCUSDT"),
    interval: str = Query(default="1h"),
    limit: int = Query(default=200, ge=10, le=1000),
    user=Depends(require_permission("market:read")),
) -> list[CandleOut]:
    if interval not in SUPPORTED_INTERVALS:
        raise HTTPException(status_code=400, detail=f"unsupported interval {interval}")
    try:
        rows = await market_service().get_candles(symbol.upper(), interval, limit=limit)
    except MarketDataUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return [
        CandleOut(
            open_time=c.open_time,
            close_time=c.close_time,
            open=str(c.open),
            high=str(c.high),
            low=str(c.low),
            close=str(c.close),
            volume=str(c.volume),
            is_closed=c.is_closed,
        )
        for c in rows
    ]


@router.get("/orderbook")
async def orderbook(
    symbol: str = Query(default="BTCUSDT"),
    user=Depends(require_permission("market:read")),
) -> dict:
    try:
        book = await market_service().get_order_book(symbol.upper())
    except MarketDataUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return book.to_dict()


@router.get("/quality", response_model=list[QualityOut])
async def quality(
    interval: str = Query(default="1h"),
    user=Depends(require_permission("market:read")),
) -> list[QualityOut]:
    svc = market_service()
    out: list[QualityOut] = []
    for symbol in settings.tracked_symbols:
        try:
            await svc.get_candles(symbol, interval, limit=200)
        except MarketDataUnavailable:
            continue
        report = svc.quality_report(symbol, interval)
        if report is None:
            continue
        d = report.to_dict()
        out.append(
            QualityOut(
                symbol=d["symbol"],
                interval=d["interval"],
                score=str(d["score"]),
                passed=d["passed"],
                candle_count=d["candle_count"],
                expected_count=d["expected_count"],
                gap_count=d["gap_count"],
                duplicate_count=d["duplicate_count"],
                invalid_ohlc_count=d["invalid_ohlc_count"],
                outlier_count=d["outlier_count"],
                issues=d["issues"],
                checked_at=report.checked_at,
            )
        )
    return out
