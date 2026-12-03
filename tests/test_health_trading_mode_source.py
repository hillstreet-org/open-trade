"""The /health trading_mode must come from config, not a hardcoded constant.

Why this exists
---------------
``.github/workflows/maintenance.yml``'s ``config-drift`` job asserts that the
deployed service reports ``trading_mode == "paper"``. That assertion is the
only thing standing between a misconfigured deployment and a silent "all good".

Before this fix, ``health()`` never passed ``trading_mode`` at all. The field
was filled in by the ``HealthOut`` default, so the endpoint reported ``"paper"``
no matter what the service was configured with. The drift gate therefore could
never fail: it was asserting a constant against itself.

The test below pins the property that makes the gate meaningful: the value the
endpoint emits is the *configured* one, so a deployment that sets a different
mode is reported as such instead of being masked by a default.
"""

from __future__ import annotations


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
