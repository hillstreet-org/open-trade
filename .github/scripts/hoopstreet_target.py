"""Read-only preflight: refuse the legacy project and unreconciled production code."""
from __future__ import annotations

import ast
import json
import os
import re
from pathlib import Path
from typing import Mapping

ROOT = Path(__file__).resolve().parents[2]


class DeploymentBlocked(RuntimeError):
    pass


def verify_target(*, root: Path = ROOT, environ: Mapping[str, str] | None = None) -> dict:
    env = os.environ if environ is None else environ
    target = json.loads((root / "deploy/hoopstreet.production.json").read_text())
    expected = {
        "RAILWAY_PROJECT_ID": target["project_id"],
        "RAILWAY_ENVIRONMENT_ID": target["environment_id"],
        "SVC_API": target["services"]["api"],
        "SVC_WEB": target["services"]["web"],
        "PUBLIC_API_URL": target["api_url"],
        "PUBLIC_APP_URL": target["app_url"],
    }
    errors = []
    for name, value in expected.items():
        if env.get(name) and env[name].rstrip("/") != value.rstrip("/"):
            errors.append(f"{name} does not match the reviewed HoopStreet target")
    if env.get("SVC_WORKER"):
        errors.append("HoopStreet has no standalone worker; refusing to deploy the legacy worker")
    if target.get("source_parity_verified") is not True:
        errors.append("Production source parity is unverified (D1 and Clerk reconciliation required)")
    config = ast.parse((root / "apps/api/app/config.py").read_text())
    settings_cls = next(n for n in config.body if isinstance(n, ast.ClassDef) and n.name == "Settings")
    fields = {n.target.id for n in settings_cls.body
              if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)}
    missing = sorted(set(target["required_backend_fields"]) - fields)
    if missing:
        errors.append("Repository lacks production backend fields: " + ", ".join(missing))
    sha = env.get("GITHUB_SHA", "")
    if not re.fullmatch(r"[0-9a-f]{40}", sha) or env.get("HOOPSTREET_APPROVED_SHA") != sha:
        errors.append("An explicit HOOPSTREET_APPROVED_SHA matching GITHUB_SHA is required")
    if errors:
        raise DeploymentBlocked("; ".join(errors))
    return target


if __name__ == "__main__":
    try:
        verify_target()
    except DeploymentBlocked as exc:
        raise SystemExit(f"::error::{exc}") from exc
    print("HoopStreet target, source compatibility and explicit commit approval verified")
