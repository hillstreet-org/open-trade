"""Synchronous transport for the AI provider fallback chain.

``services/ai_failover.py`` owns the *policy*: which providers are eligible, in
what order, how a failure cools a provider down, and what the attempt log looks
like. It speaks ``httpx.AsyncClient`` because the API request path is async.

The agent cycle, however, runs inside a synchronous SQLAlchemy session and
cannot await. Rather than duplicate the policy - which is how two call sites
drift apart - this module reuses every piece of it and swaps only the HTTP
client. One policy, two transports.

The boundary is unchanged: this only ever calls a model provider's
``/chat/completions`` endpoint. It has no exchange client, no order path and no
credential other than the provider key the operator already stored.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Mapping

import httpx
from sqlalchemy.orm import Session

from ..crypto import SecretDecryptionError
from . import ai_providers as svc
from .ai_failover import (
    DEFAULT_COOLDOWN_SECONDS,
    MAX_ATTEMPTS,
    Attempt,
    FailoverResult,
    _extract_text,
    _models_for,
    _payload,
    build_chain,
    in_cooldown,
    mark_failed,
    mark_ok,
)


def chat_completion_sync(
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
    when the whole chain is exhausted, which is what lets the agent cycle fall
    back to its deterministic summary instead of failing the run.
    """
    chain = build_chain(db, user_id)
    if not chain:
        return FailoverResult(
            ok=False,
            error="no enabled AI provider with a stored key is configured",
        )

    attempts: list[Attempt] = []

    for row in chain:
        if len(attempts) >= MAX_ATTEMPTS:
            break
        if in_cooldown(row.id):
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
                with httpx.Client(timeout=timeout, follow_redirects=True) as client:
                    response = client.post(
                        url,
                        headers=svc._auth_headers(row.provider, api_key),
                        json=_payload(model, messages, max_tokens, temperature),
                    )
            except httpx.HTTPError as exc:
                elapsed = int((time.monotonic() - started) * 1000)
                attempts.append(
                    Attempt(
                        row.id,
                        row.provider,
                        model,
                        False,
                        None,
                        f"unreachable: {type(exc).__name__}",
                        elapsed,
                    )
                )
                continue

            elapsed = int((time.monotonic() - started) * 1000)
            if response.status_code >= 400:
                # Do not echo the body: some providers reflect the key in errors.
                attempts.append(
                    Attempt(
                        row.id,
                        row.provider,
                        model,
                        False,
                        response.status_code,
                        f"HTTP {response.status_code}",
                        elapsed,
                    )
                )
                continue

            try:
                body = response.json()
            except ValueError:
                attempts.append(
                    Attempt(
                        row.id,
                        row.provider,
                        model,
                        False,
                        response.status_code,
                        "non-JSON body",
                        elapsed,
                    )
                )
                continue

            text = _extract_text(body)
            if not text:
                attempts.append(
                    Attempt(
                        row.id,
                        row.provider,
                        model,
                        False,
                        response.status_code,
                        "empty completion",
                        elapsed,
                    )
                )
                continue

            attempts.append(
                Attempt(row.id, row.provider, model, True, response.status_code, None, elapsed)
            )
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
