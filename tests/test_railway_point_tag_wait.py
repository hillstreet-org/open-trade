"""Regression tests for .github/scripts/railway_point_tag.py.

The tag-based deploy script (rollback / staging) used to accept the *previous*
deployment's SUCCESS as the result of the deployment it had just triggered:
right after ``serviceInstanceDeployV2`` Railway has not created the new
deployment yet, so ``deployments(first: 1)`` still returns the old one. A failed
deploy was therefore reported as successful and the workflow exited 0.

This is the same defect PR #117 fixes in ``railway_deploy.py``; this script is
the tag-based counterpart and had the identical bug.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / ".github" / "scripts" / "railway_point_tag.py"


def _load(monkeypatch):
    # Isolate deployment-state tests from the separately tested production preflight.
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import hoopstreet_target
    monkeypatch.setattr(hoopstreet_target, "verify_target", lambda: {
        "environment_id": "env-1", "services": {"api": "svc-api", "web": "svc-web"},
    })
    monkeypatch.setenv("RAILWAY_TOKEN", "test-token")
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_ID", "env-1")
    monkeypatch.setenv("TARGET_TAG", "v0.1.0-sha.abc1234")
    monkeypatch.setenv("SVC_API", "svc-api")
    monkeypatch.setenv("SVC_WORKER", "svc-worker")
    monkeypatch.setenv("SVC_WEB", "svc-web")
    spec = importlib.util.spec_from_file_location("railway_point_tag", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.resolve_digest = lambda image_ref: "hillstreet/open-trade@sha256:deadbeef"
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    return module


def _fake_gql(module, monkeypatch, new_status, lag_polls=2):
    """Simulate Railway: the new deployment appears only after ``lag_polls``."""
    states = {}

    def fake_gql(query, variables=None):
        state = states.setdefault(variables["serviceId"], {"deployed": False, "polls": 0})
        if "serviceInstanceDeployV2" in query:
            state["deployed"] = True
            state["polls"] = 0
            return {"serviceInstanceDeployV2": True}
        if "serviceConnect" in query:
            return {"serviceConnect": {"id": "x", "name": "x"}}
        state["polls"] += 1
        if not state["deployed"] or state["polls"] <= lag_polls:
            return {"deployments": {"edges": [{"node": {"id": "OLD", "status": "SUCCESS"}}]}}
        return {"deployments": {"edges": [{"node": {"id": "NEW", "status": new_status}}]}}

    monkeypatch.setattr(module, "gql", fake_gql)


@pytest.mark.parametrize("status", ["FAILED", "CRASHED", "REMOVED"])
def test_failed_deploy_is_not_reported_as_success(monkeypatch, status):
    module = _load(monkeypatch)
    _fake_gql(module, monkeypatch, status)
    assert module.main() == 1


def test_successful_deploy_still_passes(monkeypatch):
    module = _load(monkeypatch)
    _fake_gql(module, monkeypatch, "SUCCESS")
    assert module.main() == 0


def test_wait_ignores_previous_deployment(monkeypatch):
    """wait_for must not settle on the pre-existing deployment's SUCCESS."""
    module = _load(monkeypatch)
    seen = {"n": 0}

    def fake_gql(query, variables=None):
        seen["n"] += 1
        if seen["n"] <= 2:
            return {"deployments": {"edges": [{"node": {"id": "OLD", "status": "SUCCESS"}}]}}
        return {"deployments": {"edges": [{"node": {"id": "NEW", "status": "FAILED"}}]}}

    monkeypatch.setattr(module, "gql", fake_gql)
    assert module.wait_for("svc-api", "api", previous_id="OLD") == "FAILED"
