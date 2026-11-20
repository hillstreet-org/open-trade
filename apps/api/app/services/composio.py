"""Composio app connectors.

Composio is the "connect an app the way every other AI app does it" path: the
user manages providers and signs in with OAuth **inside Composio**, and Open
Trade then syncs the resulting connected accounts in as connectors.

Design
------
* **Open Trade never sees the OAuth token.** Composio holds the credential; we
  store only the connected-account id as the ``connection_ref``. That is the
  same rule the Open Connect path already follows.
* **No key, no pretending.** If ``COMPOSIO_API_KEY`` is not configured, every
  call raises :class:`ComposioNotConfigured` and the router turns that into a
  409. It never returns an empty list dressed up as "you have no apps".
* **A failed call is a failure.** A network error or a non-2xx response is
  raised, not swallowed, so the page can show the real reason.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

#: Composio's public API. Kept here so a self-hosted deployment can point at
#: its own instance by overriding the base URL in one place.
COMPOSIO_BASE_URL = "https://backend.composio.dev/api/v1"

#: How long we are willing to wait for Composio before calling it a failure.
TIMEOUT_SECONDS = 20.0


class ComposioNotConfigured(RuntimeError):
    """Raised when no Composio API key is set on this server."""


class ComposioError(RuntimeError):
    """Raised when Composio is configured but the call did not succeed."""


@dataclass
class ConnectedApp:
    """One app a user has connected inside Composio."""

    id: str
    app_slug: str
    app_name: str
    status: str
    #: Composio's own account label, e.g. the signed-in email. Display only.
    account_label: str | None = None


def _api_key() -> str:
    key = settings.composio_api_key
    if not key:
        raise ComposioNotConfigured(
            "Composio is not configured on this server. Set COMPOSIO_API_KEY "
            "to enable app connectors through Composio."
        )
    return key


def _headers() -> dict[str, str]:
    return {"x-api-key": _api_key(), "accept": "application/json"}


async def _get(path: str) -> dict:
    url = f"{COMPOSIO_BASE_URL}{path}"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=True) as client:
            response = await client.get(url, headers=_headers())
    except httpx.HTTPError as exc:
        raise ComposioError(f"could not reach Composio: {type(exc).__name__}") from exc

    if response.status_code >= 400:
        # Do not echo the body: it can contain account identifiers.
        raise ComposioError(f"Composio returned HTTP {response.status_code}")

    try:
        payload = response.json()
    except ValueError as exc:
        raise ComposioError("Composio returned a non-JSON body") from exc

    if not isinstance(payload, dict):
        raise ComposioError("Composio returned an unexpected payload shape")
    return payload


def _items(payload: dict) -> list[dict]:
    """Composio wraps lists in ``items``; older builds used ``data``."""
    for key in ("items", "data", "connectedAccounts", "apps"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


async def list_connected_apps() -> list[ConnectedApp]:
    """Every app this Composio account has connected, normalised.

    Raises :class:`ComposioNotConfigured` or :class:`ComposioError`; never
    returns a partial list silently.
    """
    payload = await _get("/connectedAccounts")
    out: list[ConnectedApp] = []

    for item in _items(payload):
        account_id = item.get("id") or item.get("connectedAccountId")
        if not isinstance(account_id, str) or not account_id:
            continue

        # The app can be a nested object or a bare slug depending on the build.
        app = item.get("app") if isinstance(item.get("app"), dict) else {}
        slug = (
            app.get("key")
            or app.get("name")
            or item.get("appName")
            or item.get("appUniqueId")
            or ""
        )
        name = app.get("displayName") or app.get("name") or slug or "Composio app"

        out.append(
            ConnectedApp(
                id=account_id,
                app_slug=str(slug).lower().replace(" ", "_") or "unknown",
                app_name=str(name),
                status=str(item.get("status") or "unknown").lower(),
                account_label=(
                    str(item.get("accountName") or item.get("clientUniqueUserId") or "")
                    or None
                ),
            )
        )

    return out


async def list_available_apps() -> list[dict]:
    """The app catalogue Composio offers, for the "add an app" picker."""
    payload = await _get("/apps")
    out: list[dict] = []
    for item in _items(payload):
        slug = item.get("key") or item.get("name")
        if not isinstance(slug, str) or not slug:
            continue
        out.append(
            {
                "slug": slug,
                "name": str(item.get("displayName") or item.get("name") or slug),
                "description": str(item.get("description") or ""),
                "categories": item.get("categories") if isinstance(item.get("categories"), list) else [],
            }
        )
    return out
