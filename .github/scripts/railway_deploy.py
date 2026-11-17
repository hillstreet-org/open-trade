#!/usr/bin/env python3
"""Point Railway services at the Docker Hub digests just published.

Railway's CLI rejects a workspace token (``rlwy_wksp_...``); its public GraphQL
API accepts it. This script therefore talks to the API directly.

For each service it:
  1. reads the current image so the repository name is preserved,
  2. reconnects the service to ``<repo>@<digest>`` (an immutable reference),
  3. triggers a deployment and waits for it to settle.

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
ENVIRONMENT_ID = os.environ["RAILWAY_ENVIRONMENT_ID"]

SERVICES = [
    ("api", os.environ["SVC_API"], "hillstreet/open-trade"),
    ("worker", os.environ["SVC_WORKER"], "hillstreet/open-trade"),
    ("web", os.environ["SVC_WEB"], "hillstreet/open-trade"),
]


def digest_for(component: str) -> str:
    """Read the digest the build job wrote for this component.

    A matrix job cannot publish per-component outputs, so each leg uploads
    ``digests/<component>.digest`` and the deploy job downloads them all.
    """
    path = os.path.join("digests", f"{component}.digest")
    if os.path.exists(path):
        value = open(path).read().strip()
        if value:
            return value
    # Fall back to an explicit env var if one was supplied.
    return os.environ.get(f"DIGEST_{component.upper()}", "").strip()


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
            "User-Agent": "open-trade-ci/1.0 (+https://github.com/hillstreet-ph/open-trade)",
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


def wait_for(service_id: str, label: str, timeout_s: int = 900) -> str:
    deadline = time.time() + timeout_s
    status = "UNKNOWN"
    while time.time() < deadline:
        data = gql(LATEST, {"environmentId": ENVIRONMENT_ID, "serviceId": service_id})
        edges = data["deployments"]["edges"]
        if edges:
            status = edges[0]["node"]["status"]
            if status in {"SUCCESS", "FAILED", "CRASHED", "REMOVED", "SKIPPED"}:
                return status
        time.sleep(15)
    return status


def main() -> int:
    failures: list[str] = []
    for label, service_id, repo in SERVICES:
        digest = digest_for(label)
        if not digest:
            print(f"[{label}] no digest produced \u2014 skipping")
            failures.append(f"{label}: no digest")
            continue

        image = f"{repo}@{digest}"
        print(f"[{label}] connecting {image}")
        gql(CONNECT, {"serviceId": service_id, "image": image})

        print(f"[{label}] deploying")
        gql(DEPLOY, {"environmentId": ENVIRONMENT_ID, "serviceId": service_id})

        status = wait_for(service_id, label)
        print(f"[{label}] deployment status: {status}")
        if status != "SUCCESS":
            failures.append(f"{label}: {status}")

    if failures:
        print("::error::Railway deployment failures: " + "; ".join(failures))
        return 1
    print("All Railway services deployed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
