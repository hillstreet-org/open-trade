"""Tests for the read-only Binance integration and analytics.

Coverage map (each numbered block below maps to a required area):

1. market-data parsing & schema validation
2. rate-limit handling (429 / 418 / Retry-After)
3. deduplication (candles, snapshots, financial records)
4. timestamp handling (UTC, ms→datetime, gaps, freshness)
5. monetary precision (Decimal, no float drift)
6. profit calculations (P&L decomposition, incomplete marking)
7. actual-versus-simulated separation
8. database access controls (tenant scoping, RLS policy presence)
9. failure recovery (retry, backoff, circuit breaker, job retry/dead)
10. read-only enforcement (no write routes, no credential, no mutating action)
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
