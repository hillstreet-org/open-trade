"""Composio must speak v3, and must fail loudly when it cannot.

The Integrations page was returning::

    {"error": "This endpoint is no longer available. Please upgrade to v3 APIs. "}

That is Composio's HTTP 410 for the retired v1 REST surface. The client was
calling ``/api/v1/apps`` and ``/api/v1/connectedAccounts``; both are gone. These
tests pin the v3 contract so the client cannot silently drift back:

* the base URL is ``/api/v3`` and no v1 path is ever built;
* list responses are read from the v3 ``items`` envelope, with cursor paging;
* exactly one auth mode is sent (Composio 401s on both at once);
* a missing key is a 409, a bad key is a 502 - never an empty list pretending
  the account has no apps.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.config import settings
from app.services import composio


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    monkeypatch.setattr(settings, "composio_api_key", "ak_test_project_key")
    monkeypatch.setattr(settings, "composio_org_api_key", "oak_test_org_key")


def _run(coro):
    return asyncio.run(coro)


def _mock(monkeypatch, handler):
    """Route the client's httpx calls through ``handler``."""
    real = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(composio.httpx, "AsyncClient", factory)


def test_base_url_is_v3():
    assert composio.COMPOSIO_BASE_URL.endswith("/api/v3")
    assert "/v1" not in composio.COMPOSIO_BASE_URL


def test_connected_apps_are_read_from_the_v3_envelope(monkeypatch):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "ca_1",
                        "status": "ACTIVE",
                        "toolkit": {"slug": "gmail", "name": "Gmail"},
                        "alias": "me@example.com",
                    }
                ],
                "next_cursor": None,
                "total_pages": 1,
            },
        )

    _mock(monkeypatch, handler)
    apps = _run(composio.list_connected_apps())

    assert [a.app_slug for a in apps] == ["gmail"]
    assert apps[0].id == "ca_1"
    assert apps[0].status == "active"
    assert apps[0].account_label == "me@example.com"
    assert seen and "/api/v3/connected_accounts" in seen[0]
    assert all("/api/v1" not in url for url in seen)


def test_paging_follows_next_cursor(monkeypatch):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "cursor=" in str(request.url):
            return httpx.Response(200, json={"items": [{"id": "ca_2", "toolkit": {"slug": "slack"}}]})
        return httpx.Response(
            200,
            json={"items": [{"id": "ca_1", "toolkit": {"slug": "gmail"}}], "next_cursor": "abc"},
        )

    _mock(monkeypatch, handler)
    apps = _run(composio.list_connected_apps())

    assert [a.id for a in apps] == ["ca_1", "ca_2"]
    assert len(calls) == 2


def test_only_one_auth_mode_is_sent(monkeypatch):
    headers: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        headers.append(dict(request.headers))
        return httpx.Response(200, json={"items": []})

    _mock(monkeypatch, handler)
    _run(composio.list_connected_apps())

    assert "x-api-key" in headers[0]
    assert "x-org-api-key" not in headers[0]


def test_org_key_is_used_when_no_project_key(monkeypatch):
    monkeypatch.setattr(settings, "composio_api_key", None)
    headers: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        headers.append(dict(request.headers))
        return httpx.Response(200, json={"items": []})

    _mock(monkeypatch, handler)
    _run(composio.list_connected_apps())

    assert headers[0].get("x-org-api-key") == "oak_test_org_key"
    assert "x-api-key" not in headers[0]


def test_missing_key_raises_not_configured(monkeypatch):
    monkeypatch.setattr(settings, "composio_api_key", None)
    monkeypatch.setattr(settings, "composio_org_api_key", None)

    with pytest.raises(composio.ComposioNotConfigured):
        _run(composio.list_connected_apps())


def test_http_error_is_raised_not_swallowed(monkeypatch):
    _mock(monkeypatch, lambda request: httpx.Response(401, json={"error": "bad key"}))

    with pytest.raises(composio.ComposioError) as exc:
        _run(composio.list_connected_apps())
    assert "401" in str(exc.value)


def test_retired_v1_410_is_reported_as_an_error(monkeypatch):
    """The exact failure the user saw must never come back as an empty list."""
    _mock(
        monkeypatch,
        lambda request: httpx.Response(
            410, json={"error": "This endpoint is no longer available. Please upgrade to v3 APIs. "}
        ),
    )

    with pytest.raises(composio.ComposioError) as exc:
        _run(composio.list_connected_apps())
    assert "410" in str(exc.value)


def test_health_reports_the_version_it_spoke(monkeypatch):
    _mock(monkeypatch, lambda request: httpx.Response(200, json={"items": [], "total_items": 42}))

    result = _run(composio.health())
    assert result["ok"] is True
    assert result["api_version"] == "v3"
    assert result["toolkits_total"] == 42


def test_connect_link_requires_an_auth_config(monkeypatch):
    """v3's link endpoint needs an auth_config_id; say so instead of 500ing."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/auth_configs"):
            return httpx.Response(200, json={"items": []})
        raise AssertionError("link must not be called without an auth config")

    _mock(monkeypatch, handler)

    with pytest.raises(composio.ComposioError) as exc:
        _run(composio.create_connect_link("gmail", "user-1"))
    assert "auth config" in str(exc.value)


def test_connect_link_returns_the_redirect_url(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/auth_configs"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {"id": "ac_1", "is_composio_managed": True},
                        {"id": "ac_2", "is_composio_managed": False},
                    ]
                },
            )
        return httpx.Response(
            200,
            json={"redirect_url": "https://backend.composio.dev/link/xyz", "connected_account_id": "ca_9"},
        )

    _mock(monkeypatch, handler)
    link = _run(composio.create_connect_link("gmail", "user-1"))

    assert link["redirect_url"].startswith("https://backend.composio.dev/link/")
    # The Composio-managed config is preferred: the user only has to sign in.
    assert link["auth_config_id"] == "ac_1"
