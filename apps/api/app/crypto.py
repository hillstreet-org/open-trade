"""Server-side secret encryption for provider API keys and TOTP secrets.

Design
------
* **Ciphertext only.** A plaintext provider key or TOTP secret is never written
  to the database, never logged, and never returned by the API. The API returns
  a masked form (``sk-…4f2a``) and a short fingerprint so an operator can tell
  two keys apart without being able to read either.
* **Two layers, matching the InsForge schema.** ``*_secret_ref`` columns hold a
  *name* (``OPENAI_API_KEY``) so a deployment can resolve the value from the
  platform secret manager; ``*_ciphertext`` holds the value encrypted with the
  application key. Either layer alone is useless.
* **Key source.** ``OPEN_TRADE_SECRETS_KEY``. In development a key is derived
  from the JWT secret so the app boots with zero configuration; production
  refuses to start without an explicit key (see ``config.validate_for_runtime``).
* **Algorithm.** Fernet (AES-128-CBC + HMAC-SHA256, authenticated). A tampered
  ciphertext raises instead of decrypting to garbage.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging

from cryptography.fernet import Fernet, InvalidToken

from .config import settings

logger = logging.getLogger(__name__)

_DEV_DERIVATION_LABEL = b"open-trade-dev-secrets-v1"


class SecretDecryptionError(RuntimeError):
    """Raised when a stored ciphertext cannot be authenticated/decrypted."""


def _fernet() -> Fernet:
    raw = settings.secrets_key
    if raw:
        # Accept either a real Fernet key or an arbitrary high-entropy string.
        try:
            return Fernet(raw.encode())
        except (ValueError, TypeError):
            digest = hashlib.sha256(raw.encode()).digest()
            return Fernet(base64.urlsafe_b64encode(digest))
    # Development fallback: deterministic, derived from the JWT secret. Never
    # used in production because validate_for_runtime() blocks a boot without
    # an explicit OPEN_TRADE_SECRETS_KEY.
    digest = hashlib.sha256(_DEV_DERIVATION_LABEL + settings.jwt_secret.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def secrets_key_configured() -> bool:
    """True when an explicit application secrets key is present."""
    return bool(settings.secrets_key)


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a secret for storage. Returns an opaque token."""
    if not plaintext:
        raise ValueError("refusing to encrypt an empty secret")
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt_secret(token: str) -> str:
    """Decrypt a stored secret. Raises ``SecretDecryptionError`` on tamper."""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError, TypeError) as exc:
        raise SecretDecryptionError(
            "stored secret could not be decrypted with the configured key"
        ) from exc


def mask_secret(plaintext: str) -> str:
    """A display-safe form: provider prefix plus the last four characters.

    ``sk-or-v1-9e61…f2196`` -> ``sk-or-v1-…2196``. Short secrets are fully
    masked so a 6-character key cannot be reconstructed from the mask.
    """
    if not plaintext:
        return ""
    if len(plaintext) <= 8:
        return "•" * len(plaintext)
    prefix = plaintext[:8] if plaintext.startswith(("sk-", "sk_", "xai-")) else plaintext[:4]
    return f"{prefix}…{plaintext[-4:]}"


def secret_fingerprint(ciphertext: str) -> str:
    """Stable, non-reversible display identifier for a *stored* secret.

    Takes the Fernet ciphertext, never the plaintext. The ciphertext is
    already a keyed AEAD output, so hashing it is not password hashing and
    reveals nothing about the key: it only gives operators a short, stable
    handle to tell two stored keys apart. Callers must pass
    ``provider.api_key_ciphertext``.
    """
    return hashlib.sha256(ciphertext.encode()).hexdigest()[:12]


def mask_secret(plaintext: str) -> str:
    """A display-safe form: provider prefix plus the last four characters.

    ``sk-or-v1-9e61…f2196`` -> ``sk-or-v1-…2196``. Short secrets are fully
    masked so a 6-character key cannot be reconstructed from the mask.
    """
    if not plaintext:
        return ""
    if len(plaintext) <= 8:
        return "•" * len(plaintext)
    prefix = plaintext[:8] if plaintext.startswith(("sk-", "sk_", "xai-")) else plaintext[:4]
    return f"{prefix}…{plaintext[-4:]}"


# Domain-separation key for display fingerprints. This is NOT a secret and NOT
# a password hash: it only makes the fingerprint unlinkable to a plain SHA-256
# of the value, so a leaked fingerprint cannot be matched against a rainbow
# table. Secrets themselves are protected by Fernet, never by this function.
_FINGERPRINT_DOMAIN = b"open-trade/secret-fingerprint/v1"


def secret_fingerprint(plaintext: str) -> str:
    """Stable, non-reversible display identifier for a secret (12 hex chars)."""
    digest = hashlib.blake2b(
        plaintext.encode(), key=_FINGERPRINT_DOMAIN, digest_size=16
    )
    return digest.hexdigest()[:12]


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
