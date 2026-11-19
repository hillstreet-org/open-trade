"""Regression test for the inbound MCP ``get_risk`` tool's check payload.

The tool used to build each check with ``getattr(c, "code", None)``, but
``RiskCheck`` has no ``code`` field - it has ``rule``, ``severity``,
``message``, ``observed``, ``threshold`` and ``passed``. Every check therefore
came back as ``{"code": null, ...}`` with ``rule`` and ``passed`` missing, so an
external agent could not tell which rule fired or whether it passed.

The payload must match ``RiskCheck.to_dict`` - the same shape ``/risk/summary``
returns - so the two surfaces cannot drift apart.
"""

from __future__ import annotations

from decimal import Decimal

from app.services import mcp_gateway
from app.services.risk import RiskCheck


def test_get_risk_serialises_checks_with_rule_and_passed():
    check = RiskCheck(
        rule="max_open_positions",
        severity="info",
        message="1 open positions (limit 5)",
        passed=True,
    )
    payload = mcp_gateway._risk_checks_payload([check])
    assert payload == [
        {
            "rule": "max_open_positions",
            "severity": "info",
            "message": "1 open positions (limit 5)",
            "observed": None,
            "threshold": None,
            "passed": True,
        }
    ]
    # The old bug: a "code" key that was always null, and no "rule"/"passed".
    assert "code" not in payload[0]


def test_get_risk_payload_matches_risk_summary_shape():
    """The MCP tool and /risk/summary must serialise a check identically."""
    check = RiskCheck(
        rule="max_drawdown",
        severity="critical",
        message="drawdown 12% from peak (limit 10%)",
        observed=Decimal("12"),
        threshold=Decimal("10"),
        passed=False,
    )
    assert mcp_gateway._risk_checks_payload([check]) == [check.to_dict()]
