#!/usr/bin/env python3
"""Point Railway services at a published image tag (rollback / staging deploy).

Why this exists
---------------
Railway's CLI rejects a *workspace* token (``rlwy_wksp_...``) with
"Invalid RAILWAY_TOKEN"; the same token is accepted by Railway's public GraphQL
API. The forward deploy path (``railway_deploy.py``) already talks to the API
for that reason. This script is the tag-based counterpart, used by the
rollback workflow and by the staging deploy step.

For each service it:

  1. reconnects the service to ``<repo>:<tag><suffix>`` (an immutable tag),
  2. triggers a deployment and waits for it to settle.

Exits non-zero if any service fails to reach SUCCESS.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

API = "https://backboard.railway.app/graphql/v2"
TOKEN = os.environ["RAILWAY_TOKEN"]
ENVIRONMENT_ID = os.environ.get("RAILWAY_ENVIRONMENT_ID", "")
TAG = os.environ["TARGET_TAG"]
REPO = os.environ.get("TARGET_REPO", "hillstreet/open-trade")

ALL_SERVICES = {
    "api": ("SVC_API", ""),
    "worker": ("SVC_WORKER", "-worker"),
    "web": ("SVC_WEB", "-web"),
}

# ``TARGET_COMPONENTS`` lets a caller deploy a subset (the staging release
# workflow only builds the api image). Default: every component.
_wanted = os.environ.get("TARGET_COMPONENTS", "").strip()
_names = [n.strip() for n in _wanted.split(",") if n.strip()] if _wanted else list(ALL_SERVICES)
for _n in _names:
    if _n not in ALL_SERVICES:
        raise SystemExit(f"unknown component {_n!r}; expected one of {sorted(ALL_SERVICES)}")

SERVICES = [(name, os.environ.get(ALL_SERVICES[name][0], ""), ALL_SERVICES[name][1]) for name in _names]


def resolve_digest(image_ref: str) -> str:
    """Resolve ``repo:tag`` to an immutable ``repo@sha256:...`` reference.

    Docker Hub's registry API is used directly so the script needs no docker
    CLI and no registry credentials for a public repository. Connecting Railway
    by digest (rather than by tag) is what makes a rollback deterministic: a
    later re-tag can never change what the service runs.
    """
    repo, _, tag = image_ref.rpartition(":")
    if "/" not in repo:  # no namespace -> not a full ref
        raise SystemExit(f"cannot parse image reference {image_ref!r}")
    namespace, _, name = repo.partition("/")
    token_url = (
        "https://auth.docker.io/token?service=registry.docker.io"
        f"&scope=repository:{namespace}/{name}:pull"
    )
    with urllib.request.urlopen(token_url, timeout=60) as resp:
        token = json.loads(resp.read().decode())["token"]
    req = urllib.request.Request(
        f"https://registry-1.docker.io/v2/{namespace}/{name}/manifests/{tag}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": (
                "application/vnd.oci.image.index.v1+json,"
                "application/vnd.docker.distribution.manifest.list.v2+json,"
                "application/vnd.docker.distribution.manifest.v2+json"
            ),
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        digest = resp.headers.get("Docker-Content-Digest", "")
    if not digest.startswith("sha256:"):
        raise SystemExit(f"could not resolve a digest for {image_ref!r}")
    return f"{repo}@{digest}"


def gql(query: str, variables: dict | None = None) -> dict:
    payload = json.dumps({"query": query, "variables": variables or {}}).encode()
    req = urllib.request.Request(
        API,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {TOKEN}",
            # Railway sits behind Cloudflare, which rejects the default
            # urllib User-Agent with error 1010.
            "User-Agent": "open-trade-ci/1.0 (+https://github.com/hillstreet-org/open-trade)",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:  # pragma: no cover - network path
        raise SystemExit(f"Railway API HTTP {exc.code}: {exc.read().decode()[:400]}")
    if body.get("errors"):
        raise SystemExit(f"Railway API error: {json.dumps(body['errors'])[:600]}")
    return body["data"]


CONNECT = """
mutation($serviceId: String!, $image: String!) {
  serviceConnect(id: $serviceId, input: { image: $image }) { id name }
}
"""

DEPLOY = """
mutation($environmentId: String!, $serviceId: String!) {
  serviceInstanceDeployV2(environmentId: $environmentId, serviceId: $serviceId)
}
"""

LATEST = """
query($environmentId: String!, $serviceId: String!) {
  deployments(first: 1, input: { environmentId: $environmentId, serviceId: $serviceId }) {
    edges { node { id status } }
  }
}
"""

TERMINAL = {"SUCCESS", "FAILED", "CRASHED", "REMOVED", "SKIPPED"}


def latest_deployment(service_id: str) -> dict | None:
    data = gql(LATEST, {"environmentId": ENVIRONMENT_ID, "serviceId": service_id})
    edges = data["deployments"]["edges"]
    return edges[0]["node"] if edges else None


def wait_for(service_id: str, label: str, previous_id: str | None, timeout_s: int = 900) -> str:
    """Wait for the deployment this run triggered to reach a terminal state.

    ``deployments(first: 1)`` returns the newest deployment, but right after
    ``serviceInstanceDeployV2`` Railway has not created the new one yet, so the
    first polls still return the PREVIOUS deployment. Accepting its SUCCESS
    reported a failed deploy as successful. We therefore ignore any deployment
    whose id equals the one that existed before we triggered, and only settle on
    a terminal status for a *different* (i.e. the new) deployment.
    """
    deadline = time.time() + timeout_s
    status = "UNKNOWN"
    while time.time() < deadline:
        node = latest_deployment(service_id)
        if node and node["id"] != previous_id:
            status = node["status"]
            if status in TERMINAL:
                return status
        time.sleep(15)
    return status


def main() -> int:
    # No API request or service mutation may precede this read-only preflight.
    global ENVIRONMENT_ID
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from hoopstreet_target import DeploymentBlocked, verify_target

    try:
        target = verify_target()
    except DeploymentBlocked as exc:
        print(f"::error::{exc}")
        return 1
    ENVIRONMENT_ID = target["environment_id"]
    names = [n.strip() for n in _wanted.split(",") if n.strip()] if _wanted else list(target["services"])
    if any(name not in target["services"] for name in names):
        print("::error::Requested component is not part of HoopStreet production")
        return 1
    services = [(name, target["services"][name], ALL_SERVICES[name][1]) for name in names]
    failures: list[str] = []
    for label, service_id, suffix in services:
        image_ref = f"{REPO}:{TAG}{suffix}"
        image = resolve_digest(image_ref)
        print(f"[{label}] reconnecting to {image}")
        gql(CONNECT, {"serviceId": service_id, "image": image})

        # Record the deployment that exists BEFORE we trigger, so the wait
        # below cannot mistake it for the one this run creates.
        previous = latest_deployment(service_id)
        previous_id = previous["id"] if previous else None

        print(f"[{label}] deploying")
        gql(DEPLOY, {"environmentId": ENVIRONMENT_ID, "serviceId": service_id})

        status = wait_for(service_id, label, previous_id)
        print(f"[{label}] deployment status: {status}")
        if status != "SUCCESS":
            failures.append(f"{label}: {status}")

    if failures:
        print("::error::Railway deploy failures: " + "; ".join(failures))
        return 1
    print("All Railway services deployed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
