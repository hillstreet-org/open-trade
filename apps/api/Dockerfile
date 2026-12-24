# syntax=docker/dockerfile:1
#
# Open Trade API image.
#
# Two things this file gets right that are easy to get wrong:
#   1. The working directory never changes between the migration step and the
#      app process, so `alembic upgrade head` and the API open the same database.
#   2. It runs as a non-root user.

FROM python:3.15-slim AS base

# The publishing workflows pass APP_VERSION / GIT_SHA as build-args. Without
# these ARG/ENV lines the build-arg was silently dropped and the image could
# not report which release it was: /api/v1/health always said 0.1.0.
ARG APP_VERSION=0.1.0
ARG GIT_SHA=""

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_VERSION=${APP_VERSION} \
    GIT_SHA=${GIT_SHA}

WORKDIR /app

# Build tooling is needed for a couple of wheels; curl is used by HEALTHCHECK.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl \
    && rm -rf /var/lib/apt/lists/*

# --- dependencies -----------------------------------------------------------
COPY packages/market_data /app/packages/market_data
COPY packages/simulation /app/packages/simulation
COPY agents /app/agents
COPY apps/api /app/apps/api
COPY database /app/database
COPY alembic.ini /app/alembic.ini
COPY apps/api/requirements-otel.txt /app/requirements-otel.txt

RUN pip install --no-cache-dir \
        -e /app/packages/market_data \
        -e /app/packages/simulation \
        -e /app/agents \
        -e /app/apps/api \
        -r /app/requirements-otel.txt

# --- runtime ----------------------------------------------------------------
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/var/state /data/state \
    && chown -R appuser:appuser /app /data

# The entrypoint runs as root only long enough to fix ownership of a mounted
# volume, then drops to uid 10001 via setpriv. `util-linux` provides setpriv.
RUN apt-get update \
    && apt-get install -y --no-install-recommends util-linux \
    && rm -rf /var/lib/apt/lists/*

COPY --chmod=0755 apps/api/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

# Deliberately NOT `USER appuser`: the entrypoint needs root to chown a
# root-owned volume mount, and drops privileges itself before exec'ing.

# The app package lives in apps/api, so put it on the import path rather than
# changing directory (changing directory is what broke the migration/app
# database agreement in the original image).
ENV PYTHONPATH=/app/apps/api \
    OPEN_TRADE_SQLITE_DIR=/app/var/state

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT:-8000}/api/v1/health/live" || exit 1

# Migrations run from /app where alembic.ini lives; uvicorn then imports the
# app from PYTHONPATH. Both resolve the same database URL.
CMD ["sh", "-c", "alembic upgrade head && exec opentelemetry-instrument uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
