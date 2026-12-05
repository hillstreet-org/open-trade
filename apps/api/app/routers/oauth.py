"""OAuth 2.0 authorization-code login with PKCE.

Flow
----
1. ``GET /oauth/providers`` — which providers this deployment can offer.
2. ``GET /oauth/{provider}/authorize`` — mints ``state`` + a PKCE
   ``code_verifier``/``code_challenge`` (S256), stores the verifier **encrypted**
   with a 10-minute expiry, and returns the provider's authorize URL.
3. The browser goes to the provider, which redirects back to the frontend with
   ``?code=…&state=…``.
4. ``POST /oauth/callback`` — consumes the state row (single use), exchanges the
   code at the provider's token endpoint with the verifier, reads the profile,
   links or creates the local user, and issues the same session tokens as
   password login.

Security notes
--------------
* PKCE is mandatory and always S256; there is no plain-verifier path.
* ``state`` is single-use and expiring, which is what stops CSRF on the callback.
* Provider access/refresh tokens are **not persisted**. Only the identity link
  (provider + account id + email) is stored, matching the InsForge schema where
  ``token_secret_ref`` is a reference and the tokens live with the provider.
* An OAuth login never bypasses MFA: if the linked user has MFA enrolled, the
  callback returns an MFA challenge instead of a session.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record_audit
from ..config import settings
from ..crypto import decrypt_secret, encrypt_secret
from ..db import get_db
from ..mfa import issue_mfa_challenge
from ..models import OAuthAuthorizationRequest, OAuthIdentity, User
from ..schemas import (
    MFARequiredOut,
    OAuthAuthorizeOut,
    OAuthCallbackIn,
    OAuthIdentityOut,
    OAuthProviderOut,
    TokenResponse,
    UserOut,
)
from ..security import (
    CurrentUser, bearer, create_access_token, issue_refresh_token, looks_like_personal_token,
)
from .mfa import mfa_required_for

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/oauth", tags=["oauth"])

PROVIDERS: dict[str, dict[str, str]] = {
    "google": {"display_name": "Google"},
    "github": {"display_name": "GitHub"},
    "auth0": {"display_name": "Auth0"},
}


def _config(provider: str) -> dict[str, str | None]:
    if provider == "google":
        return {
            "client_id": settings.oauth_google_client_id,
            "client_secret": settings.oauth_google_client_secret,
            "authorize_url": settings.oauth_google_authorize_url,
            "token_url": settings.oauth_google_token_url,
            "userinfo_url": settings.oauth_google_userinfo_url,
            "scopes": settings.oauth_google_scopes,
        }
    if provider == "github":
        return {
            "client_id": settings.oauth_github_client_id,
            "client_secret": settings.oauth_github_client_secret,
            "authorize_url": settings.oauth_github_authorize_url,
            "token_url": settings.oauth_github_token_url,
            "userinfo_url": settings.oauth_github_userinfo_url,
            "scopes": settings.oauth_github_scopes,
        }
    if provider == "auth0":
        issuer = (settings.oauth_auth0_issuer or "").rstrip("/")
        try:
            url = urlsplit(issuer)
            if (
                url.scheme != "https" or not url.hostname or url.netloc != url.hostname
                or url.path or url.query or url.fragment
            ):
                issuer = ""
        except ValueError:
            issuer = ""
        return {
            "issuer": f"{issuer}/" if issuer else None,
            "client_id": settings.oauth_auth0_client_id if issuer else None,
            "client_secret": settings.oauth_auth0_client_secret,
            "authorize_url": f"{issuer}/authorize",
            "token_url": f"{issuer}/oauth/token",
            "scopes": "openid profile email",
        }
    raise HTTPException(status_code=404, detail=f"unknown OAuth provider '{provider}'")


def _is_configured(provider: str) -> bool:
    cfg = _config(provider)
    return bool(cfg["client_id"] and cfg["client_secret"])


def _pkce_pair() -> tuple[str, str]:
    """Return ``(verifier, challenge)`` using the S256 method."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode().rstrip("=")
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


@router.get("/providers", response_model=list[OAuthProviderOut])
def list_providers() -> list[OAuthProviderOut]:
    """Public: the login page needs this before anyone is signed in."""
    out: list[OAuthProviderOut] = []
    for key, meta in PROVIDERS.items():
        configured = _is_configured(key)
        out.append(
            OAuthProviderOut(
                provider=key,
                display_name=meta["display_name"],
                configured=configured,
                authorize_url=f"{settings.api_prefix}/oauth/{key}/authorize" if configured else None,
            )
        )
    return out


@router.get("/{provider}/authorize", response_model=OAuthAuthorizeOut)
def authorize(
    provider: str,
    link_user_id: str | None = Query(default=None, description="Set to link to an existing account"),
    db: Session = Depends(get_db),
) -> OAuthAuthorizeOut:
    if link_user_id is not None:
        raise HTTPException(status_code=400, detail="Start account linking from your profile")
    return _authorize(provider, db)


@router.post("/auth0/link", response_model=OAuthAuthorizeOut)
def authorize_auth0_link(
    user: CurrentUser,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> OAuthAuthorizeOut:
    if credentials is None or looks_like_personal_token(credentials.credentials):
        raise HTTPException(status_code=403, detail="Account linking requires a signed-in session")
    return _authorize("auth0", db, user.id)


def _authorize(provider: str, db: Session, link_user_id: str | None = None) -> OAuthAuthorizeOut:
    cfg = _config(provider)
    if not _is_configured(provider):
        raise HTTPException(
            status_code=503,
            detail=(
                f"{PROVIDERS[provider]['display_name']} sign-in is not configured on this "
                "server. Set the provider client id and secret in the environment."
            ),
        )

    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)

    db.add(
        OAuthAuthorizationRequest(
            state=state,
            provider=provider,
            code_verifier_ciphertext=encrypt_secret(verifier),
            redirect_uri=settings.oauth_redirect_uri,
            link_user_id=link_user_id,
            expires_at=now + timedelta(seconds=settings.oauth_state_ttl_seconds),
        )
    )
    db.flush()

    params = {
        "response_type": "code",
        "client_id": cfg["client_id"],
        "redirect_uri": settings.oauth_redirect_uri,
        "scope": cfg["scopes"],
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if provider == "google":
        params["access_type"] = "online"
        params["prompt"] = "select_account"

    if provider == "auth0":
        params["nonce"] = state
        if link_user_id:
            params["prompt"] = "login"

    return OAuthAuthorizeOut(
        provider=provider,
        authorize_url=f"{cfg['authorize_url']}?{urlencode(params)}",
        state=state,
        code_challenge=challenge,
    )


def _consume_state(db: Session, provider: str, state: str) -> OAuthAuthorizationRequest:
    row = db.scalar(
        select(OAuthAuthorizationRequest).where(
            OAuthAuthorizationRequest.state == state,
            OAuthAuthorizationRequest.provider == provider,
        )
    )
    if row is None:
        raise HTTPException(status_code=400, detail="unknown or already-used OAuth state")
    if row.consumed_at is not None:
        raise HTTPException(status_code=400, detail="this OAuth state was already used")
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="this OAuth request expired; start again")
    row.consumed_at = datetime.now(timezone.utc)
    db.flush()
    return row


async def _exchange_code(
    provider: str, code: str, verifier: str, redirect_uri: str
) -> dict:
    cfg = _config(provider)
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
        "code_verifier": verifier,
    }
    headers = {"Accept": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(str(cfg["token_url"]), data=data, headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail=f"could not reach the {provider} token endpoint"
        ) from exc
    if response.status_code >= 400:
        raise HTTPException(
            status_code=400,
            detail=f"{provider} rejected the authorization code (HTTP {response.status_code})",
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="token endpoint returned non-JSON") from exc
    if not payload.get("access_token"):
        raise HTTPException(status_code=400, detail="token endpoint returned no access token")
    return payload


async def _fetch_profile(provider: str, access_token: str) -> tuple[str, str | None, str]:
    """Return ``(provider_account_id, email, display_name)``."""
    cfg = _config(provider)
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
    if provider == "github":
        headers["User-Agent"] = "open-trade"

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(str(cfg["userinfo_url"]), headers=headers)
            if response.status_code >= 400:
                raise HTTPException(
                    status_code=502, detail=f"{provider} profile request failed"
                )
            profile = response.json()

            email = profile.get("email")
            if provider == "github" and not email:
                # GitHub hides the primary email unless it is public; ask the
                # dedicated endpoint for the verified primary address.
                emails = await client.get(
                    "https://api.github.com/user/emails", headers=headers
                )
                if emails.status_code < 400:
                    for entry in emails.json() or []:
                        if entry.get("primary") and entry.get("verified"):
                            email = entry.get("email")
                            break
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"could not reach {provider}") from exc

    if provider == "google":
        account_id = str(profile.get("sub") or "")
        name = str(profile.get("name") or profile.get("email") or "")
    else:
        account_id = str(profile.get("id") or "")
        name = str(profile.get("name") or profile.get("login") or "")

    if not account_id:
        raise HTTPException(status_code=502, detail=f"{provider} returned no account id")
    return account_id, (str(email) if email else None), name


async def _auth0_profile(tokens: dict, nonce: str) -> tuple[str, str | None, str]:
    cfg = _config("auth0")
    issuer = cfg["issuer"]
    token = tokens.get("id_token")
    if not isinstance(token, str) or not issuer:
        raise HTTPException(status_code=400, detail="Auth0 returned no identity token")
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise JWTError("Unexpected Auth0 signing algorithm or key")
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{issuer}.well-known/jwks.json")
            response.raise_for_status()
            keys = response.json()["keys"]
        key = next(
            (key for key in keys if key.get("kid") == header["kid"] and key.get("kty") == "RSA"),
            None,
        )
        if key is None:
            raise JWTError("Unknown Auth0 signing key")
        claims = jwt.decode(
            token, key, algorithms=["RS256"], issuer=issuer, audience=cfg["client_id"],
            access_token=tokens.get("access_token"),
            options={"require_exp": True, "require_iat": True, "require_sub": True,
                     "require_iss": True, "require_aud": True},
        )
        if claims.get("nonce") != nonce or not claims["sub"]:
            raise JWTError("Invalid Auth0 nonce or subject")
        audience = claims["aud"]
        if (isinstance(audience, list) and len(audience) > 1) or "azp" in claims:
            if claims.get("azp") != cfg["client_id"]:
                raise JWTError("Invalid Auth0 authorized party")
    except (JWTError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=400, detail="Invalid Auth0 identity token") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Auth0 signing keys are unavailable") from exc

    subject = hashlib.sha256(f"{issuer}\0{claims['sub']}".encode()).hexdigest()
    email = claims.get("email")
    verified_email = email if isinstance(email, str) and claims.get("email_verified") is True else None
    return subject, verified_email, str(claims.get("name") or "")


@router.post("/callback", response_model=None)
async def callback(
    payload: OAuthCallbackIn, db: Session = Depends(get_db)
) -> TokenResponse | MFARequiredOut:
    provider = payload.provider
    if not _is_configured(provider):
        raise HTTPException(status_code=503, detail=f"{provider} sign-in is not configured")

    state_row = _consume_state(db, provider, payload.state)
    try:
        verifier = decrypt_secret(state_row.code_verifier_ciphertext)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="stored PKCE verifier is unreadable") from exc

    tokens = await _exchange_code(provider, payload.code, verifier, state_row.redirect_uri)
    if provider == "auth0":
        account_id, email, display_name = await _auth0_profile(tokens, payload.state)
    else:
        account_id, email, display_name = await _fetch_profile(provider, tokens["access_token"])

    identity = db.scalar(
        select(OAuthIdentity).where(
            OAuthIdentity.provider == provider,
            OAuthIdentity.provider_account_id == account_id,
        )
    )

    if identity is not None:
        if state_row.link_user_id and identity.user_id != state_row.link_user_id:
            raise HTTPException(status_code=409, detail="This identity is linked to another account")
        user = db.get(User, identity.user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=403, detail="the linked account is disabled")
        identity.last_used_at = datetime.now(timezone.utc)
        if email and not identity.provider_email:
            identity.provider_email = email
    else:
        # Link to an existing local account by verified email, otherwise create
        # one. A new OAuth user gets the least-privileged role.
        user = None
        if provider == "auth0" and state_row.link_user_id:
            user = db.get(User, state_row.link_user_id)
            if user is None or not user.is_active:
                raise HTTPException(status_code=403, detail="the local account is disabled")
        elif email:
            user = db.scalar(select(User).where(User.email == email.lower()))
            if provider == "auth0" and user is not None:
                raise HTTPException(
                    status_code=409,
                    detail="Sign in to your existing account and link Auth0 from your profile.",
                )
        if user is None:
            if not email:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"{provider} did not return an email address, so a new account "
                        "cannot be created. Link this provider from an existing account."
                    ),
                )
            user = User(
                email=email.lower(),
                display_name=display_name or email.split("@")[0],
                # No password is ever set for an OAuth-only account; the column
                # holds a sentinel that bcrypt can never match.
                password_hash="!oauth-only-no-password",
                role="viewer",
                email_verified_at=datetime.now(timezone.utc),
                oauth_linked=True,
            )
            db.add(user)
            db.flush()

        db.add(
            OAuthIdentity(
                user_id=user.id,
                provider=provider,
                provider_account_id=account_id,
                provider_email=email,
                token_secret_ref=f"OAUTH_{provider.upper()}_{account_id[:12]}",
                scopes=str(tokens.get("scope") or "").split(),
                last_used_at=datetime.now(timezone.utc),
            )
        )
        user.oauth_linked = True
        db.flush()

    if not user.is_active:
        raise HTTPException(status_code=403, detail="the local account is disabled")

    record_audit(
        db,
        action="auth.oauth_link" if state_row.link_user_id else "auth.oauth_login",
        user_id=user.id,
        actor=user.email,
        resource_type="user",
        resource_id=user.id,
        detail={"provider": provider, "provider_account_id": account_id},
    )

    # MFA is not bypassed by an OAuth login.
    if user.mfa_enrolled:
        db.flush()
        return MFARequiredOut(
            mfa_token=issue_mfa_challenge(user),
            enrollment_required=False,
            detail="Enter the code from your authenticator app to finish signing in.",
        )

    if provider == "auth0" and settings.mfa_login_challenge_enabled and (
        mfa_required_for(user.role) or user.mfa_required
    ):
        return MFARequiredOut(
            mfa_token=issue_mfa_challenge(user),
            enrollment_required=True,
            detail="Set up your authenticator app to finish signing in.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    access, expires = create_access_token(user)
    refresh = issue_refresh_token(db, user)
    db.flush()
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        expires_at=expires,
        user=UserOut.model_validate(user),
    )


@router.get("/identities", response_model=list[OAuthIdentityOut])
def my_identities(
    user: CurrentUser, db: Session = Depends(get_db)
) -> list[OAuthIdentityOut]:
    rows = db.scalars(select(OAuthIdentity).where(OAuthIdentity.user_id == user.id))
    return [OAuthIdentityOut.model_validate(r) for r in rows]


@router.delete("/identities/{identity_id}", status_code=204, response_model=None)
def unlink_identity(
    identity_id: str, user: CurrentUser, db: Session = Depends(get_db)
) -> None:
    row = db.scalar(
        select(OAuthIdentity).where(
            OAuthIdentity.id == identity_id, OAuthIdentity.user_id == user.id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="identity not found")
    # Refuse to remove the last way in: an OAuth-only account with no password
    # and no other identity would be locked out.
    others = db.scalars(
        select(OAuthIdentity).where(
            OAuthIdentity.user_id == user.id, OAuthIdentity.id != identity_id
        )
    ).all()
    has_password = not user.password_hash.startswith("!")
    if not others and not has_password:
        raise HTTPException(
            status_code=409,
            detail="set a password before unlinking your only sign-in method",
        )
    record_audit(
        db,
        action="auth.oauth_unlink",
        user_id=user.id,
        actor=user.email,
        resource_type="oauth_identity",
        resource_id=row.id,
        detail={"provider": row.provider},
    )
    db.delete(row)
    db.flush()
