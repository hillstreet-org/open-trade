"""Client-side rate limiting.

Binance publishes per-endpoint request weights and a per-IP budget. We model it
as a token bucket measured in *weight*, not requests, because a 1000-candle
kline call costs far more than a ticker call. The bucket is the first line of
defence; 429/418 handling in the REST client is the second.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field


@dataclass(slots=True)
class TokenBucketRateLimiter:
    """Async token bucket.

    ``capacity`` tokens refill at ``capacity / window_seconds`` per second.
    ``acquire`` blocks until the requested weight is available, so callers never
    have to sleep themselves.
    """

    capacity: int = 3000
    window_seconds: float = 60.0
    _tokens: float = field(init=False)
    _updated_at: float = field(init=False)
    _lock: asyncio.Lock = field(init=False, default_factory=asyncio.Lock)

    def __post_init__(self) -> None:
        self._tokens = float(self.capacity)
        self._updated_at = time.monotonic()

    @property
    def refill_per_second(self) -> float:
        return self.capacity / self.window_seconds

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._updated_at
        if elapsed > 0:
            self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_per_second)
            self._updated_at = now

    @property
    def remaining(self) -> int:
        self._refill()
        return int(self._tokens)

    async def acquire(self, weight: int = 1, *, timeout: float | None = 30.0) -> None:
        """Wait until ``weight`` tokens are available, then consume them."""
        if weight > self.capacity:
            raise ValueError(f"weight {weight} exceeds bucket capacity {self.capacity}")
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            async with self._lock:
                self._refill()
                if self._tokens >= weight:
                    self._tokens -= weight
                    return
                deficit = weight - self._tokens
                wait = deficit / self.refill_per_second
            if deadline is not None and time.monotonic() + wait > deadline:
                raise TimeoutError(f"rate limiter could not grant {weight} tokens in time")
            await asyncio.sleep(min(wait, 1.0))

    def penalise(self, seconds: float) -> None:
        """Drain the bucket after a 429/418 so we back off hard."""
        self._refill()
        self._tokens = max(0.0, self._tokens - self.refill_per_second * seconds)
