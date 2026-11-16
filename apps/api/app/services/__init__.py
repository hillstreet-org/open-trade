"""Process-wide service singletons.

FastAPI runs one event loop per worker, so a module-level singleton is the right
scope for the market data feed and the FX converter. Each is created lazily and
torn down on shutdown.
"""

from __future__ import annotations

import logging
from decimal import Decimal

from open_trade_market_data import MarketConfig, MarketDataService
from open_trade_simulation import FXConverter, StaticFXProvider

from ..config import settings

logger = logging.getLogger(__name__)

_market: MarketDataService | None = None
_fx: FXConverter | None = None


def market_service() -> MarketDataService:
    global _market
    if _market is None:
        config = MarketConfig(
            symbols=tuple(settings.tracked_symbols),
            rest_base_url=settings.market_rest_base_url,
            ws_base_url=settings.market_ws_base_url,
            rate_limit_weight_per_minute=settings.market_rate_limit_weight_per_minute,
        )
        _market = MarketDataService(config)
    return _market


def fx_converter() -> FXConverter:
    global _fx
    if _fx is None:
        _fx = FXConverter(
            StaticFXProvider(php_per_usdt=Decimal(str(settings.fx_php_per_usdt))),
            max_age_seconds=settings.fx_max_age_seconds,
        )
    return _fx


async def startup_services() -> None:
    service = market_service()
    try:
        await service.start()
        logger.info("market data service started")
    except Exception:  # noqa: BLE001 - the API must boot even if Binance is down
        logger.exception("market data service failed to start; running degraded")


async def shutdown_services() -> None:
    global _market
    if _market is not None:
        try:
            await _market.stop()
        except Exception:  # noqa: BLE001
            logger.exception("error stopping market data service")
        _market = None
