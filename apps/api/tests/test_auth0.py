from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwk, jwt


@pytest.fixture()
def auth0(monkeypatch):
    from app.config import settings
    from app.routers import oauth

    issuer = "https://open-trade.example.auth0.com/"
    monkeypatch.setattr(settings, "oauth_auth0_issuer", issuer)
    monkeypatch.setattr(settings, "oauth_auth0_client_id", "test-client")
    monkeypatch.setattr(settings, "oauth_auth0_client_secret", "test-secret")
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = jwk.construct(private_key.public_key(), algorithm="RS256").to_dict()
    public_jwk["kid"] = "test-key"
    claims = {"iss": issuer, "aud": "test-client", "sub": "auth0|trader",
              "email": "trader@example.com", "email_verified": True}

    def provider(request):
        assert str(request.url) == f"{issuer}.well-known/jwks.json"
        return httpx.Response(200, json={"keys": [public_jwk]})

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        oauth.httpx, "AsyncClient",
        lambda **kwargs: async_client(transport=httpx.MockTransport(provider), **kwargs),
    )

    async def exchange(provider_name, code, verifier, redirect_uri):
        assert provider_name == "auth0"
        assert verifier and redirect_uri.endswith("/login")
        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {"nonce": code, "iat": now, "exp": now + timedelta(minutes=5), **claims},
            private_key, algorithm="RS256", headers={"kid": "test-key"},
        )
        return {"id_token": token, "access_token": "test-token"}

    monkeypatch.setattr(oauth, "_exchange_code", exchange)
    return claims


def _callback(client, state, nonce=None):
    return client.post(
        "/api/v1/oauth/callback",
        json={"provider": "auth0", "state": state, "code": nonce or state},
    )


def test_auth0_requires_explicit_link_before_using_existing_account(client, trader, auth0):
    authorize = "/api/v1/oauth/auth0/authorize"
    state = client.get(authorize).json()["state"]
    assert _callback(client, state).status_code == 409

    assert client.post("/api/v1/oauth/auth0/link").status_code == 401
    link = client.post("/api/v1/oauth/auth0/link", headers=trader["headers"])
    assert link.status_code == 200, link.text
    body = link.json()
    parameters = parse_qs(urlsplit(body["authorize_url"]).query)
    assert parameters["nonce"] == parameters["state"] == [body["state"]]
    assert parameters["code_challenge_method"] == ["S256"]

    linked = _callback(client, body["state"])
    assert linked.status_code == 200, linked.text
    assert linked.json()["user"]["id"] == trader["user"]["id"]
    assert _callback(client, body["state"]).status_code == 400
    login = _callback(client, client.get(authorize).json()["state"])
    assert login.status_code == 200, login.text
    assert login.json()["user"]["id"] == trader["user"]["id"]


@pytest.mark.parametrize("changes,nonce", [
    ({"iss": "https://wrong.example.auth0.com/"}, None),
    ({"aud": "wrong-client"}, None),
    ({}, "wrong-nonce"),
    ({"email": "new@example.com", "email_verified": False}, None),
])
def test_auth0_rejects_invalid_identity(client, auth0, changes, nonce):
    auth0.update(changes)
    state = client.get("/api/v1/oauth/auth0/authorize").json()["state"]
    assert _callback(client, state, nonce).status_code == 400
