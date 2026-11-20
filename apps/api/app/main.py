"""Open Trade API application."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import __version__
from .config import settings
from .observability import RequestContextMiddleware, capture_exception, init_sentry
from .ratelimit import RateLimitMiddleware
from .routers import (
    agent,
    agent_layer,
    ai_failover,
    ai_providers,
    analytics,
    auth,
    binance_earn,
    binance_readonly,
    health,
    integrations,
    mcp_endpoint,
    mcp_tokens,
    invites,
    market,
    mfa,
    notifications,
    oauth,
    portfolio,
    profile,
    risk,
    settings as settings_router,
    strategy,
    tools,
)
from .scheduler import scheduler
from .services import shutdown_services, startup_services
from .services.analytics_jobs import runner as analytics_job_runner

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("starting %s %s (%s)", settings.app_name, __version__, settings.environment)

    # Fail fast on an unsafe production configuration rather than serving
    # traffic with a development secret.
    problems = settings.validate_for_runtime()
    if problems:
        for problem in problems:
            logger.error("configuration error: %s", problem)
        raise RuntimeError("invalid production configuration: " + "; ".join(problems))

    init_sentry()
    await startup_services()
    # Seed the Settings page defaults for every existing user, so the page is
    # populated on first load instead of showing empty inputs. Idempotent.
    try:
        from .db import SessionLocal
        from .models import User
        from .services import settings_service
        from sqlalchemy import select as _select

        _db = SessionLocal()
        try:
            for _uid in _db.scalars(_select(User.id)):
                settings_service.seed(_db, _uid)
            _db.commit()
        finally:
            _db.close()
    except Exception:  # noqa: BLE001 - seeding must never block startup
        logger.warning("could not seed default settings", exc_info=True)

    await scheduler.start()
    # Read-only ingestion/analytics jobs run on their own loop so a failure here
    # can never affect the trading scheduler, and vice versa.
    await analytics_job_runner.start()
    try:
        yield
    finally:
        await analytics_job_runner.stop()
        await scheduler.stop()
        await shutdown_services()
        logger.info("shutdown complete")


app = FastAPI(
    title="Open Trade API",
    version=__version__,
    description=(
        "Paper-trading backend. Every balance, order and fill is virtual. "
        "No order reaches a real venue."
    ),
    lifespan=lifespan,
    # Interactive docs and the OpenAPI schema are development affordances.
    # In production they are off unless explicitly re-enabled.
    docs_url="/docs" if settings.docs_visible else None,
    redoc_url="/redoc" if settings.docs_visible else None,
    openapi_url="/openapi.json" if settings.docs_visible else None,
)

# Order matters: the last middleware added is the outermost. Request context
# goes outermost so every response (including rate-limit rejections) carries a
# request id.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-MFA-Challenge"],
    expose_headers=["X-Request-ID", "X-RateLimit-Limit", "X-Open-Trade-Trading-Mode"],
    max_age=600,
)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(RequestContextMiddleware)


@app.middleware("http")
async def add_trading_mode_header(request: Request, call_next):
    """State the trading mode on every response.

    This replaced ``X-Open-Trade-Simulated: true``. The mode is still declared
    on the wire — a client must never have to guess whether it is looking at
    paper or live data — but it is now a mode, not a "simulated" flag, and the
    only value this build can produce is ``paper``.
    """
    response = await call_next(request)
    response.headers["X-Open-Trade-Trading-Mode"] = "paper"
    return response


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    """Report the error, return a generic body.

    The response deliberately carries no exception text, stack trace or SQL:
    those leak schema and infrastructure detail to the caller. The detail goes
    to the log and to Sentry, correlated by request id.
    """
    request_id = getattr(request.state, "request_id", None)
    logger.exception("unhandled error on %s %s (request_id=%s)", request.method, request.url.path, request_id)
    capture_exception(
        exc,
        tags={
            "path": request.url.path,
            "method": request.method,
            "request_id": request_id or "unknown",
        },
    )
    return JSONResponse(
        status_code=500,
        content={
            "detail": "internal server error",
            "request_id": request_id,
        },
    )


for router in (
    auth.router,
    profile.router,
    mfa.router,
    oauth.router,
    invites.router,
    market.router,
    portfolio.router,
    strategy.router,
    agent.router,
    agent_layer.router,
    risk.router,
    analytics.router,
    binance_earn.router,
    binance_readonly.router,
    ai_providers.router,
    ai_failover.router,
    tools.router,
    notifications.router,
    integrations.router,
    mcp_tokens.router,
    mcp_endpoint.router,
    settings_router.router,
    health.router,
):
    app.include_router(router, prefix=settings.api_prefix)


@app.get("/")
def root() -> dict:
    return {
        "name": settings.app_name,
        "version": __version__,
        "docs": "/docs",
        "api": settings.api_prefix,
        "trading_mode": "paper",
        "live_trading": False,
        "notice": "Paper trading only. No real funds are involved.",
    }
