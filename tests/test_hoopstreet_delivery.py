"""No production mutation is allowed with stale target IDs or unverified source."""
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".github/scripts"))
from hoopstreet_target import DeploymentBlocked, verify_target  # noqa: E402

SHA = "a" * 40


@pytest.fixture
def compatible(tmp_path):
    target = json.loads((ROOT / "deploy/hoopstreet.production.json").read_text())
    target["source_parity_verified"] = True
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy/hoopstreet.production.json").write_text(json.dumps(target))
    cfg = tmp_path / "apps/api/app/config.py"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("class Settings:" + chr(10) + "".join(
        f"    {name}: str = ''" + chr(10) for name in target["required_backend_fields"]
    ))
    return tmp_path


def approval():
    return {"GITHUB_SHA": SHA, "HOOPSTREET_APPROVED_SHA": SHA}


def test_checked_in_target_is_canonical_but_not_ready():
    with pytest.raises(DeploymentBlocked, match="source parity is unverified"):
        verify_target(root=ROOT, environ=approval())


def test_reviewed_compatible_source_accepts_exact_commit(compatible):
    target = verify_target(root=compatible, environ=approval())
    assert set(target["services"]) == {"api", "web"}
    assert target["app_url"] == "https://app.hoopstreet.space"


@pytest.mark.parametrize("key", ["RAILWAY_PROJECT_ID", "RAILWAY_ENVIRONMENT_ID", "SVC_API", "SVC_WEB", "PUBLIC_API_URL", "PUBLIC_APP_URL"])
def test_stale_environment_identifiers_are_rejected(compatible, key):
    with pytest.raises(DeploymentBlocked, match=key):
        verify_target(root=compatible, environ={**approval(), key: "legacy-target"})


def test_legacy_worker_is_never_promoted(compatible):
    with pytest.raises(DeploymentBlocked, match="no standalone worker"):
        verify_target(root=compatible, environ={**approval(), "SVC_WORKER": "legacy-worker"})


@pytest.mark.parametrize("env", [{}, {"GITHUB_SHA": SHA}, {"GITHUB_SHA": SHA, "HOOPSTREET_APPROVED_SHA": "b" * 40}])
def test_missing_or_wrong_commit_approval_is_rejected(compatible, env):
    with pytest.raises(DeploymentBlocked, match="explicit HOOPSTREET_APPROVED_SHA"):
        verify_target(root=compatible, environ=env)


def test_source_parity_flag_cannot_hide_missing_runtime_support(compatible):
    (compatible / "apps/api/app/config.py").write_text("class Settings: pass")
    with pytest.raises(DeploymentBlocked, match="lacks production backend fields"):
        verify_target(root=compatible, environ=approval())


@pytest.mark.parametrize("filename", ["railway_deploy.py", "railway_point_tag.py"])
def test_preflight_blocks_before_any_network_mutation(filename, monkeypatch):
    for key in ["RAILWAY_TOKEN", "RAILWAY_ENVIRONMENT_ID", "SVC_API", "SVC_WEB", "SVC_WORKER", "TARGET_TAG"]:
        monkeypatch.setenv(key, "test-only")
    spec = importlib.util.spec_from_file_location("guarded_" + filename.removesuffix(".py"), ROOT / ".github/scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    def network_forbidden(*args, **kwargs):
        raise AssertionError("network mutation attempted before preflight")
    monkeypatch.setattr(module, "gql", network_forbidden)
    assert module.main() == 1


def test_both_deployment_entrypoints_require_preflight():
    for filename in ["railway_deploy.py", "railway_point_tag.py"]:
        source = (ROOT / ".github/scripts" / filename).read_text()
        assert "target = verify_target()" in source
