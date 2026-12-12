"""AI provider management: encrypted keys, masking, connection tests.

Design
------
* **The key never comes back.** ``POST`` accepts a plaintext key, encrypts it,
  stores the ciphertext plus a masked display form and a fingerprint, and
  returns only the masked form. There is no endpoint that returns plaintext.
* **Rotation is a write, revocation is a tombstone.** Rotating replaces the
  ciphertext and bumps the fingerprint; revoking clears the ciphertext, marks
  ``revoked_at`` and disables the row, so the audit trail keeps the fact that a
  provider existed without keeping a usable credential.
* **The connection test is a real call.** It hits the provider's own models
  endpoint with the decrypted key and records the outcome. A test that cannot
  reach the provider reports the failure rather than claiming success.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..crypto import (
    SecretDecryptionError,
    decrypt_secret,
    encrypt_secret,
    mask_secret,
    secret_fingerprint,
)
from ..models import AIProvider

logger = logging.getLogger(__name__)

# The provider catalogue. ``base_url`` is the default an operator can override
# (that is the whole point of the "custom OpenAI-compatible" option).
PROVIDER_CATALOG: dict[str, dict[str, object]] = {
    "openai": {
        "display_name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "models_path": "/models",
        "auth": "bearer",
        "default_models": ["gpt-4o", "gpt-4o-mini", "o3-mini"],
        "docs": "https://platform.openai.com/api-keys",
    },
    "anthropic": {
        "display_name": "Anthropic",
        "base_url": "https://api.anthropic.com/v1",
        "models_path": "/models",
        "auth": "x-api-key",
        "default_models": ["claude-sonnet-4-5", "claude-haiku-4-5"],
        "docs": "https://console.anthropic.com/settings/keys",
    },
    "openrouter": {
        "display_name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "models_path": "/models",
        "auth": "bearer",
        "default_models": ["openai/gpt-4o", "anthropic/claude-sonnet-4.5"],
        "docs": "https://openrouter.ai/keys",
    },
    "nvidia": {
        "display_name": "NVIDIA",
        "base_url": "https://integrate.api.nvidia.com/v1",
        "models_path": "/models",
        "auth": "bearer",
        "default_models": [],
        "docs": "https://build.nvidia.com",
    },
    "openai_compatible": {
        "display_name": "Custom OpenAI-compatible",
        "base_url": "http://127.0.0.1:8000/v1",
        "models_path": "/models",
        "auth": "bearer",
        "default_models": [],
        "docs": "",
    },
}

SUPPORTED_PROVIDERS = tuple(PROVIDER_CATALOG)


@dataclass
class TestResult:
    ok: bool
    status_code: int | None
    model_count: int
    models: list[str]
    error: str | None
    latency_ms: int


def _auth_headers(provider: str, api_key: str) -> dict[str, str]:
    entry = PROVIDER_CATALOG.get(provider, PROVIDER_CATALOG["openai_compatible"])
    if entry["auth"] == "x-api-key":
        return {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "accept": "application/json",
        }
    return {"Authorization": f"Bearer {api_key}", "accept": "application/json"}


def _extract_models(provider: str, payload: object) -> list[str]:
    """Normalise the three shapes the providers actually return."""
    if not isinstance(payload, dict):
        return []
    raw = payload.get("data")
    if raw is None:
        raw = payload.get("models")
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            # OpenAI/OpenRouter use "id"; Anthropic uses "id" too but older
            # builds used "name".
            value = item.get("id") or item.get("name")
            if isinstance(value, str):
                out.append(value)
    return out


async def test_connection(
    provider: str, base_url: str, api_key: str, timeout: float = 15.0
) -> TestResult:
    """Call the provider's models endpoint with the real key.

    Never raises: a network failure is a failed test, not a 500.
    """
    entry = PROVIDER_CATALOG.get(provider, PROVIDER_CATALOG["openai_compatible"])
    url = base_url.rstrip("/") + str(entry["models_path"])
    started = datetime.now(timezone.utc)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.get(url, headers=_auth_headers(provider, api_key))
    except httpx.HTTPError as exc:
        elapsed = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
        return TestResult(
            ok=False,
            status_code=None,
            model_count=0,
            models=[],
            error=f"could not reach {url}: {type(exc).__name__}",
            latency_ms=elapsed,
        )

    elapsed = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
    if response.status_code >= 400:
        # Deliberately do not echo the response body: some providers reflect the
        # submitted key in an error message.
        return TestResult(
            ok=False,
            status_code=response.status_code,
            model_count=0,
            models=[],
            error=f"provider returned HTTP {response.status_code}",
            latency_ms=elapsed,
        )

    try:
        payload = response.json()
    except ValueError:
        return TestResult(
            ok=False,
            status_code=response.status_code,
            model_count=0,
            models=[],
            error="provider returned a non-JSON body",
            latency_ms=elapsed,
        )

    models = _extract_models(provider, payload)
    return TestResult(
        ok=True,
        status_code=response.status_code,
        model_count=len(models),
        models=models[:50],
        error=None,
        latency_ms=elapsed,
    )


def store_key(provider: AIProvider, api_key: str) -> None:
    """Encrypt and attach a key to a provider row. Plaintext is not retained."""
    provider.api_key_ciphertext = encrypt_secret(api_key)
    provider.api_key_masked = mask_secret(api_key)
    # Fingerprint the ciphertext, not the plaintext: it is a display handle,
    # and the plaintext must not be fed to any hash.
    provider.api_key_fingerprint = secret_fingerprint(provider.api_key_ciphertext)
    if not provider.api_key_secret_ref:
        # The row may not have been flushed yet, so fall back to the fingerprint
        # (which is stable and unique enough) rather than the primary key.
        suffix = (provider.id or provider.api_key_fingerprint or "")[-6:].upper()
        provider.api_key_secret_ref = f"AI_PROVIDER_{provider.provider.upper()}_{suffix}"


def read_key(provider: AIProvider) -> str:
    """Decrypt the stored key for an outbound call. Raises on tamper."""
    if not provider.api_key_ciphertext:
        raise SecretDecryptionError("this provider has no stored key")
    return decrypt_secret(provider.api_key_ciphertext)


def revoke_key(provider: AIProvider) -> None:
    """Destroy the stored credential but keep the row for the audit trail."""
    provider.api_key_ciphertext = None
    provider.api_key_masked = None
    provider.api_key_fingerprint = None
    provider.enabled = False
    provider.is_default = False
    provider.revoked_at = datetime.now(timezone.utc)
    provider.last_test_ok = None
    provider.last_test_error = "key revoked"


def list_providers(db: Session, user_id: str) -> list[AIProvider]:
    return list(
        db.scalars(
            select(AIProvider)
            .where(AIProvider.user_id == user_id)
            .order_by(AIProvider.created_at.asc())
        )
    )


def clear_other_defaults(db: Session, user_id: str, keep_id: str) -> None:
    for row in db.scalars(
        select(AIProvider).where(AIProvider.user_id == user_id, AIProvider.id != keep_id)
    ):
        row.is_default = False
