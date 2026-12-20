"""Standalone background-worker entrypoint.

The API starts the scheduler inside its own lifespan, which is fine for a
single-service deployment. This module exists so the scheduler can also run as
its own Railway service: it owns the periodic work (snapshots, risk checks,
agent-queue draining) without serving HTTP.

Run with::

    python -m app.worker

It is deliberately thin — all scheduling logic lives in ``app.scheduler`` so
there is exactly one implementation.
"""

from __future__ import annotations

import asyncio
import logging
import signal

from .config import settings
from .db import init_db
from .observability import init_sentry
from .scheduler import scheduler

logger = logging.getLogger(__name__)


async def _run() -> None:
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logger.info("starting open-trade worker (environment=%s)", settings.environment)

    problems = settings.validate_for_runtime()
    if problems:
        for problem in problems:
            logger.error("configuration error: %s", problem)
        raise RuntimeError("invalid production configuration: " + "; ".join(problems))

    init_sentry()
    init_db()

    stop = asyncio.Event()

    def _handle(signum: int) -> None:
        logger.info("received signal %s, shutting down", signum)
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _handle, sig)
        except NotImplementedError:  # pragma: no cover - non-POSIX
            pass

    await scheduler.start()
    logger.info("worker running; tick=%ss", settings.scheduler_tick_seconds)

    await stop.wait()

    await scheduler.stop()
    logger.info("worker stopped cleanly")


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
