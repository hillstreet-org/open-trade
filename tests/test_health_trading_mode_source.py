"""The /health trading_mode must come from config, not from a schema default.

Why this exists
---------------
``.github/workflows/maintenance.yml``'s ``config-drift`` job asserts that the
deployed service reports ``trading_mode == "paper"``. That assertion is the
only thing standing between a misconfigured deployment and a silent "all good".

Before this fix, ``HealthOut.trading_mode`` had a default of ``"paper"`` and
``health()`` never passed the field. Pydantic filled in the default, so the
endpoint reported ``"paper"`` no matter what the service was configured with.
The drift gate therefore could never fail: it was asserting a constant against
itself.

These tests pin the two properties that make the gate meaningful:

1. the field is required on the schema (a handler that forgets it is a
   validation error, not a silent "paper"), and
2. the value the endpoint emits is the configured one, so a deployment that
   sets a different mode is reported as such.
"""

from __future__ import annotations

import pytest


def test_health_out_requires_trading_mode():
    """A HealthOut built without trading_mode must raise, not default to paper."""
    from pydantic import ValidationError

    from app.schemas import HealthOut

    with pytest.raises(ValidationError):
        HealthOut(
            status="ok",
            version="0.0.0",
            environment="test",
            database={"ok": True},
            market_data={},
            scheduler={},
            agent_queue={},
            uptime_seconds=0.0,
        )


def test_health_reports_configured_trading_mode(client, state_dir, monkeypatch):
    """The endpoint must echo the configured mode, not a hardcoded constant."""
    from app.config import settings

    monkeypatch.setattr(settings, "trading_mode", "paper")
    body = client.get("/api/v1/health").json()
    assert body["trading_mode"] == "paper"

    # If the service were ever configured to something else, /health must say
    # so. This is what lets the config-drift gate detect a real drift.
    monkeypatch.setattr(settings, "trading_mode", "live")
    body = client.get("/api/v1/health").json()
    assert body["trading_mode"] == "live"
