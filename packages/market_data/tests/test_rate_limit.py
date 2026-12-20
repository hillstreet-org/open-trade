import asyncio
import time

import pytest

from open_trade_market_data.rate_limit import TokenBucketRateLimiter


@pytest.mark.asyncio
async def test_acquire_consumes_tokens():
    limiter = TokenBucketRateLimiter(capacity=100, window_seconds=60)
    await limiter.acquire(40)
    assert limiter.remaining <= 60


@pytest.mark.asyncio
async def test_acquire_blocks_when_exhausted():
    limiter = TokenBucketRateLimiter(capacity=10, window_seconds=1)
    await limiter.acquire(10)
    start = time.monotonic()
    await limiter.acquire(5)
    assert time.monotonic() - start >= 0.2


@pytest.mark.asyncio
async def test_weight_above_capacity_rejected():
    limiter = TokenBucketRateLimiter(capacity=10, window_seconds=60)
    with pytest.raises(ValueError):
        await limiter.acquire(11)


@pytest.mark.asyncio
async def test_penalise_drains_bucket():
    limiter = TokenBucketRateLimiter(capacity=100, window_seconds=60)
    limiter.penalise(60)
    assert limiter.remaining < 100
