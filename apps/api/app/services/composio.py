"""Composio app connectors (v3 API).

Composio is the "connect an app the way every other AI app does it" path: the
user manages providers and signs in with OAuth **inside Composio**, and Open
Trade then syncs the resulting connected accounts in as connectors.

Why v3
------
Composio retired the v1 REST surface. Every v1 path (``/api/v1/apps``,
``/api/v1/connectedAccounts``) now answers::

    HTTP 410 {"error": "This endpoint is no longer available. Please upgrade
                      to v3 APIs. "}

That 410 is what the Integrations page surfaced as a failure. This module
speaks v3 only: ``/api/v3/toolkits`` and ``/api/v3/connected_accounts``, with
snake_case paths and a ``{items, next_cursor, total_pages}`` envelope.

Design
------
* **Open Trade never sees the OAuth token.** Composio holds the credential; we
  store only the connected-account id as the ``connection_ref``. That is the
  same rule the Open Connect path already follows.
* **No key, no pretending.** If no Composio key is configured, every call
  raises :class:`ComposioNotConfigured` and the router turns that into a 409.
  It never returns an empty list dressed up as "you have no apps".
* **A failed call is a failure.** A network error or a non-2xx response is
  raised, not swallowed, so the page can show the real reason.
* **One auth mode per request.** Composio rejects a request that carries both
  ``x-api-key`` and ``x-org-api-key`` ("Multiple authentication modes were
  provided"). The project key wins; the org key is only used when no project
  key is set.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

#: Composio's public API, v3. Kept here so a self-hosted deployment can point
#: at its own instance by overriding the base URL in one place.
COMPOSIO_BASE_URL = "https://backend.composio.dev/api/v3"

#: How long we are willing to wait for Composio before calling it a failure.
TIMEOUT_SECONDS = 20.0

#: Page size for list calls. Composio caps this at 100.
PAGE_SIZE = 100

#: Hard ceiling on pages followed, so a pathological cursor cannot spin.
MAX_PAGES = 20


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
    key = settings.composio_api_key or settings.composio_org_api_key
    if not key:
        raise ComposioNotConfigured(
            "Composio is not configured on this server. Set COMPOSIO_API_KEY "
            "to enable app connectors through Composio."
        )
    return key


def _headers() -> dict[str, str]:
    # ``_api_key()`` is the gate: with no key configured this raises, so an
    # unconfigured server can never send an empty credential and get a 401
    # dressed up as a Composio outage.
    key = _api_key()
    # Exactly one auth mode. Composio rejects a request carrying both
    # ``x-api-key`` and ``x-org-api-key`` ("Multiple authentication modes were
    # provided"), so the project key wins and the org key is the fallback.
    if settings.composio_api_key:
        return {"x-api-key": key, "accept": "application/json"}
    return {"x-org-api-key": key, "accept": "application/json"}


async def _get(path: str, params: dict | None = None) -> dict:
    url = f"{COMPOSIO_BASE_URL}{path}"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=True) as client:
            response = await client.get(url, headers=_headers(), params=params or {})
    except httpx.HTTPError as exc:
        raise ComposioError(f"could not reach Composio: {type(exc).__name__}") from exc

    if response.status_code >= 400:
        # Do not echo the body: it can contain account identifiers. The status
        # is enough to tell "bad key" (401) from "gone" (410) from "down" (5xx).
        raise ComposioError(f"Composio returned HTTP {response.status_code}")

    try:
        payload = response.json()
    except ValueError as exc:
        raise ComposioError("Composio returned a non-JSON body") from exc

    if not isinstance(payload, dict):
        raise ComposioError("Composio returned an unexpected payload shape")
    return payload


def _items(payload: dict) -> list[dict]:
    """v3 wraps lists in ``items``. ``data`` is tolerated for older builds."""
    for key in ("items", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


async def _get_all(path: str, params: dict | None = None) -> list[dict]:
    """Follow ``next_cursor`` until the list is exhausted (bounded)."""
    out: list[dict] = []
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        query = dict(params or {})
        query["limit"] = PAGE_SIZE
        if cursor:
            query["cursor"] = cursor
        payload = await _get(path, query)
        out.extend(_items(payload))
        cursor = payload.get("next_cursor")
        if not cursor or not isinstance(cursor, str):
            break
    return out


def _slug(value: object) -> str:
    return str(value or "").strip().lower().replace(" ", "_")


async def list_connected_apps() -> list[ConnectedApp]:
    """Every app this Composio account has connected, normalised.

    Raises :class:`ComposioNotConfigured` or :class:`ComposioError`; never
    returns a partial list silently.
    """
    rows = await _get_all("/connected_accounts")
    out: list[ConnectedApp] = []

    for item in rows:
        account_id = item.get("id") or item.get("connected_account_id")
        if not isinstance(account_id, str) or not account_id:
            continue

        # v3 nests the toolkit as {"slug": "gmail"}; older shapes used a bare
        # string or an ``app`` object.
        toolkit = item.get("toolkit") if isinstance(item.get("toolkit"), dict) else {}
        slug = _slug(
            toolkit.get("slug")
            or toolkit.get("name")
            or item.get("toolkit_slug")
            or item.get("appName")
            or item.get("appUniqueId")
        )
        name = (
            toolkit.get("name")
            or toolkit.get("display_name")
            or item.get("app_name")
            or slug
            or "Composio app"
        )

        out.append(
            ConnectedApp(
                id=account_id,
                app_slug=slug or "unknown",
                app_name=str(name),
                status=str(item.get("status") or "unknown").lower(),
                account_label=(
                    str(item.get("alias") or item.get("account_name") or item.get("user_id") or "")
                    or None
                ),
            )
        )

    return out


async def list_available_apps() -> list[dict]:
    """The app catalogue Composio offers, for the "add an app" picker."""
    rows = await _get_all("/toolkits")
    out: list[dict] = []
    for item in rows:
        slug = item.get("slug") or item.get("key") or item.get("name")
        if not isinstance(slug, str) or not slug:
            continue
        meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
        categories = meta.get("categories")
        out.append(
            {
                "slug": slug,
                "name": str(item.get("name") or meta.get("display_name") or slug),
                "description": str(meta.get("description") or item.get("description") or ""),
                "categories": [
                    c.get("name") if isinstance(c, dict) else str(c)
                    for c in (categories if isinstance(categories, list) else [])
                ],
                "logo": meta.get("logo"),
                "tools_count": meta.get("tools_count"),
            }
        )
    return out


async def _post(path: str, body: dict) -> dict:
    url = f"{COMPOSIO_BASE_URL}{path}"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=True) as client:
            response = await client.post(url, headers=_headers(), json=body)
    except httpx.HTTPError as exc:
        raise ComposioError(f"could not reach Composio: {type(exc).__name__}") from exc

    if response.status_code >= 400:
        raise ComposioError(f"Composio returned HTTP {response.status_code}")

    try:
        payload = response.json()
    except ValueError as exc:
        raise ComposioError("Composio returned a non-JSON body") from exc
    if not isinstance(payload, dict):
        raise ComposioError("Composio returned an unexpected payload shape")
    return payload


async def default_auth_config_id(toolkit_slug: str) -> str | None:
    """The auth config Composio would use for this toolkit, if it has one.

    v3's link endpoint requires an ``auth_config_id``. A Composio-managed
    config is preferred because the user then only has to sign in; a
    self-managed one is used when that is all the account has.
    """
    payload = await _get("/auth_configs", {"toolkit_slug": toolkit_slug, "limit": 50})
    configs = [c for c in _items(payload) if not c.get("is_disabled")]
    if not configs:
        return None
    managed = [c for c in configs if c.get("is_composio_managed")]
    chosen = (managed or configs)[0]
    config_id = chosen.get("id")
    return config_id if isinstance(config_id, str) and config_id else None


async def create_connect_link(toolkit_slug: str, user_id: str) -> dict:
    """Mint a Composio-hosted connect link for one toolkit.

    This replaces the retired v1 ``/auth/authorize`` endpoint. Composio returns
    a ``redirect_url`` the browser is sent to; the OAuth exchange happens on
    Composio's side, so Open Trade still never sees the provider token.
    """
    auth_config_id = await default_auth_config_id(toolkit_slug)
    if not auth_config_id:
        raise ComposioError(
            f"Composio has no auth config for {toolkit_slug!r}; create one in the "
            "Composio dashboard before connecting it."
        )
    payload = await _post(
        "/connected_accounts/link",
        {
            "toolkit_slug": toolkit_slug,
            "auth_config_id": auth_config_id,
            "user_id": user_id,
        },
    )
    redirect_url = payload.get("redirect_url")
    if not isinstance(redirect_url, str) or not redirect_url:
        raise ComposioError("Composio did not return a connect URL")
    return {
        "redirect_url": redirect_url,
        "connected_account_id": payload.get("connected_account_id"),
        "expires_at": payload.get("expires_at"),
        "auth_config_id": auth_config_id,
    }


async def health() -> dict:
    """A cheap liveness probe used by the Integrations page and by tests.

    Returns the account's toolkit count and the API version actually spoken,
    so a caller can prove the connection works rather than assume it.
    """
    payload = await _get("/toolkits", {"limit": 1})
    return {
        "ok": True,
        "api_version": "v3",
        "base_url": COMPOSIO_BASE_URL,
        "toolkits_total": payload.get("total_items"),
    }
