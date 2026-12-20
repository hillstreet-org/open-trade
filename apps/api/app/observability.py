"""Sentry wiring and request correlation.

Sentry is **optional**. With no ``OPEN_TRADE_SENTRY_DSN`` the module is inert and
the API behaves exactly as before — a missing DSN must never break a boot.

What is sent
------------
Exceptions and a small, explicitly-chosen set of tags. Request bodies, headers
and query strings are *not* attached: this API handles credentials, and the
default Sentry request capture would ship them to a third party. ``send_default_pii``
is off for the same reason.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from .config import settings

logger = logging.getLogger(__name__)

_initialised = False


def init_sentry() -> bool:
    """Initialise Sentry if a DSN is configured. Returns whether it is active."""
    global _initialised
    if _initialised:
        return True
    if not settings.sentry_dsn:
        logger.info("sentry disabled: no OPEN_TRADE_SENTRY_DSN configured")
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration
    except ImportError:  # pragma: no cover - optional dependency
        logger.warning("sentry DSN set but sentry-sdk is not installed; continuing without it")
        return False

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.environment,
        release=settings.sentry_release,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        # Never ship request bodies/headers: they can contain credentials.
        send_default_pii=False,
        max_request_body_size="never",
        integrations=[StarletteIntegration(), FastApiIntegration()],
    )
    _initialised = True
    logger.info("sentry initialised (environment=%s)", settings.environment)
    return True


def capture_exception(exc: BaseException, *, tags: dict[str, str] | None = None) -> None:
    """Report an exception to Sentry when it is active; otherwise just log."""
    if _initialised:
        try:
            import sentry_sdk

            with sentry_sdk.push_scope() as scope:
                for key, value in (tags or {}).items():
                    scope.set_tag(key, value)
                sentry_sdk.capture_exception(exc)
            return
        except Exception:  # noqa: BLE001 - reporting must never raise
            logger.exception("failed to report exception to sentry")
    logger.error("unhandled exception: %s", exc, exc_info=exc)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach a request id to every response and to the log record."""

    async def dispatch(self, request: Request, call_next):  # noqa: ANN001, ANN201
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response
