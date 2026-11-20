"""AI provider failover: keep the agents running when a model or provider fails.

Why this module exists
----------------------
``services/ai_providers.py`` manages *credentials*: it stores a key encrypted,
tests it, rotates it and revokes it. It does not decide which provider a run
should use, and it has no notion of a provider being temporarily unusable. So a
single provider outage stopped the agent layer instead of moving to the next
configured provider.

This module adds the missing half: an ordered **fallback chain** over the
providers the operator has already configured, plus a short per-provider
cooldown so a provider that just failed is skipped for a while instead of being
retried on every call.

The chain
---------
1. the provider marked ``is_default``;
2. then providers whose last connection test passed;
3. then the rest, oldest first.

A provider is only eligible when it is enabled, has a stored key and has not
been revoked. A provider in cooldown is skipped but stays in the chain, so it
comes back automatically once the cooldown expires.

The boundary
------------
This module only ever calls a model provider's ``/chat/completions`` endpoint.
It has no exchange client, no order path and no credential other than the
provider key the operator stored. Failover changes *which model narrates a
paper-trading cycle*; it cannot change what the trading engine is allowed to do.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping

import httpx
from sqlalchemy.orm import Session

from ..crypto import SecretDecryptionError
from ..models import AIProvider
from . import ai_providers as svc

logger = logging.getLogger(__name__)

#: How long a provider is skipped after a failure. Long enough that a run does
#: not hammer a dead endpoint, short enough that a transient blip self-heals.
DEFAULT_COOLDOWN_SECONDS = 120.0

#: Hard ceiling on how many provider/model pairs one call may try. Prevents a
#: pathological chain from turning one agent run into dozens of outbound calls.
MAX_ATTEMPTS = 6

#: provider_id -> monotonic deadline. Process-local on purpose: a cooldown is
#: operational state, not something worth a migration or a shared cache.
_cooldown: dict[str, float] = {}


def _now() -> float:
    return time.monotonic()


def in_cooldown(provider_id: str) -> bool:
    until = _cooldown.get(provider_id)
    if until is None:
        return False
    if until <= _now():
        _cooldown.pop(provider_id, None)
        return False
    return True


def cooldown_remaining(provider_id: str) -> float:
    until = _cooldown.get(provider_id)
    if until is None:
        return 0.0
    return max(0.0, until - _now())


def mark_failed(provider_id: str, seconds: float = DEFAULT_COOLDOWN_SECONDS) -> None:
    _cooldown[provider_id] = _now() + max(0.0, seconds)


def mark_ok(provider_id: str) -> None:
    _cooldown.pop(provider_id, None)


def reset_cooldowns() -> None:
    """Clear all cooldowns. Used by tests and by an operator "retry now" action."""
    _cooldown.clear()


def _eligible(row: AIProvider) -> bool:
    return bool(row.enabled) and bool(row.api_key_ciphertext) and row.revoked_at is None


def _rank(row: AIProvider) -> tuple[int, int, datetime]:
    created = row.created_at or datetime.min.replace(tzinfo=timezone.utc)
    return (
        0 if row.is_default else 1,
        0 if row.last_test_ok else 1,
        created,
    )


def build_chain(db: Session, user_id: str) -> list[AIProvider]:
    """The ordered fallback chain for one user.

    Deterministic: the same rows always produce the same order, so a run is
    reproducible and the UI can show exactly what would be tried next.
    """
    rows = [r for r in svc.list_providers(db, user_id) if _eligible(r)]
    return sorted(rows, key=_rank)


@dataclass
class Attempt:
    provider_id: str
    provider: str
    model: str | None
    ok: bool
    status_code: int | None
    error: str | None
    latency_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "provider": self.provider,
            "model": self.model,
            "ok": self.ok,
            "status_code": self.status_code,
            "error": self.error,
            "latency_ms": self.latency_ms,
        }


@dataclass
class FailoverResult:
    ok: bool
    provider_id: str | None = None
    provider: str | None = None
    model: str | None = None
    text: str | None = None
    error: str | None = None
    attempts: list[Attempt] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "provider_id": self.provider_id,
            "provider": self.provider,
            "model": self.model,
            "text": self.text,
            "error": self.error,
            "attempts": [a.to_dict() for a in self.attempts],
        }


def _models_for(row: AIProvider) -> list[str]:
    if row.model_list:
        return list(row.model_list)
    entry = svc.PROVIDER_CATALOG.get(row.provider, {})
    return list(entry.get("default_models") or [])  # type: ignore[arg-type]


def _payload(model: str, messages: list[Mapping[str, str]], max_tokens: int, temperature: float) -> dict[str, Any]:
    return {
        "model": model,
        "messages": list(messages),
        "max_tokens": max_tokens,
        "temperature": temperature,
    }


async def chat_completion(
    db: Session,
    user_id: str,
    messages: list[Mapping[str, str]],
    *,
    max_tokens: int = 900,
    temperature: float = 0.0,
    timeout: float = 45.0,
    cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
) -> FailoverResult:
    """Try each provider/model in the chain until one answers.

    Never raises for a provider failure: a failed attempt is recorded and the
    next candidate is tried. The caller gets ``ok=False`` with the attempt log
    when the whole chain is exhausted, which is what lets the agent layer fall
    back to its deterministic narrator instead of failing the run.
    """
    chain = build_chain(db, user_id)
    if not chain:
        return FailoverResult(
            ok=False,
            error="no enabled AI provider with a stored key is configured",
        )

    attempts: list[Attempt] = []
    skipped: list[str] = []

    for row in chain:
        if len(attempts) >= MAX_ATTEMPTS:
            break
        if in_cooldown(row.id):
            skipped.append(row.id)
            continue

        try:
            api_key = svc.read_key(row)
        except SecretDecryptionError as exc:
            attempts.append(
                Attempt(row.id, row.provider, None, False, None, f"key unreadable: {exc}", 0)
            )
            mark_failed(row.id, cooldown_seconds)
            continue

        for model in _models_for(row):
            if len(attempts) >= MAX_ATTEMPTS:
                break
            url = row.base_url.rstrip("/") + "/chat/completions"
            started = time.monotonic()
            try:
                async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                    response = await client.post(
                        url,
                        headers=svc._auth_headers(row.provider, api_key),
                        json=_payload(model, messages, max_tokens, temperature),
                    )
            except httpx.HTTPError as exc:
                elapsed = int((time.monotonic() - started) * 1000)
                attempts.append(
                    Attempt(row.id, row.provider, model, False, None, f"unreachable: {type(exc).__name__}", elapsed)
                )
                continue

            elapsed = int((time.monotonic() - started) * 1000)
            if response.status_code >= 400:
                # Do not echo the body: some providers reflect the key in errors.
                attempts.append(
                    Attempt(row.id, row.provider, model, False, response.status_code, f"HTTP {response.status_code}", elapsed)
                )
                continue

            try:
                body = response.json()
            except ValueError:
                attempts.append(
                    Attempt(row.id, row.provider, model, False, response.status_code, "non-JSON body", elapsed)
                )
                continue

            text = _extract_text(body)
            if not text:
                attempts.append(
                    Attempt(row.id, row.provider, model, False, response.status_code, "empty completion", elapsed)
                )
                continue

            attempts.append(Attempt(row.id, row.provider, model, True, response.status_code, None, elapsed))
            mark_ok(row.id)
            row.last_tested_at = datetime.now(timezone.utc)
            row.last_test_ok = True
            row.last_test_error = None
            db.flush()
            return FailoverResult(
                ok=True,
                provider_id=row.id,
                provider=row.provider,
                model=model,
                text=text,
                attempts=attempts,
            )

        # Every model on this provider failed: cool the provider down.
        mark_failed(row.id, cooldown_seconds)
        row.last_tested_at = datetime.now(timezone.utc)
        row.last_test_ok = False
        row.last_test_error = attempts[-1].error if attempts else "all models failed"
        db.flush()

    return FailoverResult(
        ok=False,
        error=(
            "every provider in the fallback chain failed"
            if attempts
            else "every provider in the fallback chain is in cooldown"
        ),
        attempts=attempts,
    )


def _extract_text(body: Any) -> str | None:
    """Pull the assistant text out of the three response shapes in use."""
    if not isinstance(body, dict):
        return None
    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message")
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, str) and content.strip():
                    return content.strip()
                if isinstance(content, list):
                    parts = [
                        p.get("text")
                        for p in content
                        if isinstance(p, dict) and isinstance(p.get("text"), str)
                    ]
                    joined = "".join(parts).strip()
                    if joined:
                        return joined
            text = first.get("text")
            if isinstance(text, str) and text.strip():
                return text.strip()
    # Anthropic-style top-level content blocks.
    content = body.get("content")
    if isinstance(content, list):
        parts = [p.get("text") for p in content if isinstance(p, dict) and isinstance(p.get("text"), str)]
        joined = "".join(parts).strip()
        if joined:
            return joined
    return None


def chain_status(db: Session, user_id: str) -> list[dict[str, Any]]:
    """The chain as the UI shows it: order, eligibility and cooldown."""
    out: list[dict[str, Any]] = []
    for index, row in enumerate(build_chain(db, user_id), start=1):
        out.append(
            {
                "position": index,
                "provider_id": row.id,
                "provider": row.provider,
                "display_name": row.display_name,
                "base_url": row.base_url,
                "models": _models_for(row),
                "is_default": row.is_default,
                "last_test_ok": row.last_test_ok,
                "last_test_error": row.last_test_error,
                "last_tested_at": row.last_tested_at.isoformat() if row.last_tested_at else None,
                "in_cooldown": in_cooldown(row.id),
                "cooldown_remaining_seconds": round(cooldown_remaining(row.id), 1),
            }
        )
    return out
