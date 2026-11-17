"""Process-wide service singletons.

FastAPI runs one event loop per worker, so a module-level singleton is the right
scope for the market data feed and the FX converter. Each is created lazily and
torn down on shutdown.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from decimal import Decimal

from open_trade_market_data import MarketConfig, MarketDataService
from open_trade_simulation import FXConverter, LiveFXProvider, StaticFXProvider

from ..config import settings

logger = logging.getLogger(__name__)

_market: MarketDataService | None = None
_fx: FXConverter | None = None
_fx_task: asyncio.Task | None = None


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


def _build_fx() -> FXConverter:
    """Pick the FX provider from configuration.

    ``live`` (the default) quotes PHP per USDT from public endpoints and keeps
    refreshing on its own; ``static`` pins the reference rate for tests and for
    an air-gapped deployment.
    """
    provider_name = (settings.fx_provider or "live").strip().lower()
    if provider_name == "static":
        provider = StaticFXProvider(php_per_usdt=Decimal(str(settings.fx_php_per_usdt)))
    else:
        provider = LiveFXProvider(timeout_seconds=settings.fx_timeout_seconds)
    return FXConverter(
        provider,
        max_age_seconds=settings.fx_max_age_seconds,
        fallback_php_per_usdt=Decimal(str(settings.fx_php_per_usdt)),
    )


def fx_converter() -> FXConverter:
    global _fx
    if _fx is None:
        _fx = _build_fx()
    return _fx


async def _fx_refresh_loop(interval: float) -> None:
    """Keep the cached rate warm so no request ever waits on a vendor.

    This runs on its own tick rather than on request, so the displayed rate and
    its ``observed_at`` advance without anyone opening the page. A failure is
    logged and retried next tick; the last good rate keeps its true timestamp.
    """
    while True:
        try:
            await asyncio.sleep(interval)
            rate = await fx_converter().rate(force=True)
            logger.debug("fx refreshed: %s php/usdt from %s", rate.php_per_usdt, rate.source)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the loop must never die
            logger.exception("fx refresh failed; keeping last known rate")


async def startup_services() -> None:
    global _fx_task
    service = market_service()
    try:
        await service.start()
        logger.info("market data service started")
    except Exception:  # noqa: BLE001 - the API must boot even if Binance is down
        logger.exception("market data service failed to start; running degraded")

    # Prime the FX rate before the first request so the dashboard never shows a
    # placeholder, then keep it fresh in the background.
    converter = fx_converter()
    try:
        await converter.rate(force=True)
    except Exception:  # noqa: BLE001
        logger.exception("initial fx quote failed; serving fallback constant")

    if settings.fx_refresh_interval_seconds > 0 and provider_is_live():
        _fx_task = asyncio.create_task(
            _fx_refresh_loop(settings.fx_refresh_interval_seconds),
            name="fx-refresh",
        )


def provider_is_live() -> bool:
    return (settings.fx_provider or "live").strip().lower() != "static"


async def shutdown_services() -> None:
    global _market, _fx_task
    if _fx_task is not None:
        _fx_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await _fx_task
        _fx_task = None
    if _market is not None:
        try:
            await _market.stop()
        except Exception:  # noqa: BLE001
            logger.exception("error stopping market data service")
        _market = None
