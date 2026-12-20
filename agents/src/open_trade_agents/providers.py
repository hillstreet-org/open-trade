"""AI provider registry, wired to ``open_trade.ai_providers``.

The database row is the *configuration*; this module is the *client*. The two
are joined by a **secret reference**, never by a key:

    ai_providers.api_key_secret_ref = 'OPENROUTER_API_KEY'
    secret store (Railway env / InsForge secret_store) -> the actual key

That indirection is the whole point. A database dump, a backup, a log line or a
``repr()`` of a provider object can never contain a usable credential, because
the credential is not in the row and is not in this object until the moment a
request is made.

Supported providers
-------------------
``openai``             OpenAI Chat Completions
``openrouter``         OpenRouter (OpenAI-compatible, extra attribution headers)
``anthropic``          Anthropic Messages API
``openai_compatible``  any OpenAI-compatible endpoint (vLLM, LM Studio, Ollama, ...)
``google``             Gemini's OpenAI-compatible endpoint
``mistral``            Mistral's OpenAI-compatible endpoint
``local``              a self-hosted OpenAI-compatible endpoint

Everything except Anthropic speaks the OpenAI wire format, so there is one
adapter for all of them and a second, small one for Anthropic. That is a
deliberate reduction in surface area: fewer code paths means fewer places for a
key to leak or a response to be mis-parsed.

What this module will never do
------------------------------
* It never writes a key to a log, an exception message, a ``repr`` or a database.
* It never places an order. There is no trading method here at all.
* It never silently falls back to a different provider - a missing key is an
  error the caller must see, not something to paper over with a guess.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Protocol, Sequence

import httpx

logger = logging.getLogger(__name__)

__all__ = [
    "ProviderError",
    "ProviderAuthError",
    "ProviderUnavailable",
    "ProviderRecord",
    "ResolvedProvider",
    "SecretResolver",
    "EnvSecretResolver",
    "MappingSecretResolver",
    "NullSecretResolver",
    "ProviderRegistry",
    "ProviderAdapter",
    "OpenAICompatibleAdapter",
    "AnthropicAdapter",
    "adapter_for",
    "PROVIDER_KINDS",
    "OPENROUTER_BASE_URL",
    "redact",
]

#: The provider kinds the database CHECK constraint accepts. ``openrouter`` is
#: added by the agent-layer migration; the rest predate it.
PROVIDER_KINDS: tuple[str, ...] = (
    "openai",
    "openrouter",
    "anthropic",
    "openai_compatible",
    "google",
    "mistral",
    "local",
    "nvidia",
)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

#: Provider kinds that may legitimately be called without a credential.
_KEYLESS_KINDS: frozenset[str] = frozenset({"local", "openai_compatible"})

#: Providers that speak the OpenAI wire format.
_OPENAI_WIRE: frozenset[str] = frozenset(
    {"openai", "openrouter", "openai_compatible", "google", "mistral", "local", "nvidia"}
)

#: A key shorter than this is almost certainly a placeholder, not a credential.
_MIN_KEY_LEN = 16


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ProviderError(RuntimeError):
    """Base class for provider failures. Never carries key material."""


class ProviderAuthError(ProviderError):
    """The provider rejected the credential, or no credential could be resolved."""


class ProviderUnavailable(ProviderError):
    """The provider could not be reached, or returned a non-auth error."""


# ---------------------------------------------------------------------------
# Redaction
# ---------------------------------------------------------------------------


def redact(value: str | None, *, keep: int = 4) -> str:
    """Render a secret as ``sk-…abcd`` for logs and error messages.

    Anything shorter than ``keep * 2`` characters is fully masked, because
    showing four of eight characters is not redaction.
    """
    if not value:
        return "<unset>"
    if len(value) <= keep * 2:
        return "*" * len(value)
    return f"{value[:keep]}…{value[-keep:]}"


# ---------------------------------------------------------------------------
# Secret resolution
# ---------------------------------------------------------------------------


class SecretResolver(Protocol):
    """Turns a secret *reference* into a secret *value*.

    Implementations must return ``None`` for an unknown reference rather than
    raising, so the caller can produce one clear error naming the reference.
    """

    def resolve(self, ref: str) -> str | None: ...


class EnvSecretResolver:
    """Resolve references from the process environment.

    This is the production path: Railway injects ``OPENROUTER_API_KEY`` and the
    app reads it at call time. Nothing is cached on disk.
    """

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self._environ = environ if environ is not None else os.environ

    def resolve(self, ref: str) -> str | None:
        value = self._environ.get(ref)
        if value is None:
            return None
        value = value.strip()
        return value or None


class MappingSecretResolver:
    """Resolve references from an in-memory mapping. For tests and local dev."""

    def __init__(self, secrets: Mapping[str, str] | None = None) -> None:
        self._secrets = dict(secrets or {})

    def resolve(self, ref: str) -> str | None:
        value = self._secrets.get(ref)
        return value.strip() if value else None

    def put(self, ref: str, value: str) -> None:
        self._secrets[ref] = value


class NullSecretResolver:
    """Resolve nothing. The safe default when no secret store is configured."""

    def resolve(self, ref: str) -> str | None:  # noqa: ARG002 - protocol signature
        return None


def fetch_openrouter_free_models(
    *,
    timeout: float = 30.0,
    client: httpx.Client | None = None,
) -> list[str]:
    """Return currently listed OpenRouter ``:free`` model slugs, sorted.

    The public ``/models`` catalogue needs no key. ``:free`` slugs are the
    OpenRouter zero-price model variants; this never selects paid models.
    Fetch again whenever refreshing a provider's ``model_list``.
    """
    owns_client = client is None
    http = client or httpx.Client(timeout=timeout)
    try:
        response = http.get(
            f"{OPENROUTER_BASE_URL}/models",
            headers={"User-Agent": "Open Trade free-model sync"},
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderUnavailable(f"OpenRouter /models discovery failed: {type(exc).__name__}") from None
    finally:
        if owns_client:
            http.close()

    data = payload.get("data") if isinstance(payload, Mapping) else None
    if not isinstance(data, list):
        raise ProviderUnavailable("OpenRouter /models discovery returned unexpected payload")

    model_ids: set[str] = set()
    for item in data:
        if not isinstance(item, Mapping):
            continue
        model_id = str(item.get("id") or "").strip()
        if model_id.endswith(":free"):
            model_ids.add(model_id)
    return sorted(model_ids)


# ---------------------------------------------------------------------------
# The database row
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProviderRecord:
    """One ``open_trade.ai_providers`` row, as the runtime sees it.

    ``api_key_secret_ref`` is a *name*, not a key. This object is safe to log.
    """

    id: str
    provider: str
    display_name: str
    base_url: str
    api_key_secret_ref: str | None = None
    model_list: tuple[str, ...] = ()
    enabled: bool = True
    is_default: bool = False
    user_id: str | None = None

    def __post_init__(self) -> None:
        if self.provider not in PROVIDER_KINDS:
            raise ProviderError(
                f"unknown provider kind {self.provider!r}; expected one of {PROVIDER_KINDS}"
            )
        if not self.base_url.startswith(("http://", "https://")):
            raise ProviderError(f"provider {self.id!r} has a non-http base_url")

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "ProviderRecord":
        """Build from a database row / API payload.

        ``model_list`` arrives as a JSON array from Postgres and may arrive as a
        JSON string from a REST client; both are accepted.
        """
        models = row.get("model_list") or ()
        if isinstance(models, str):
            import json

            try:
                models = json.loads(models)
            except ValueError:
                models = ()
        return cls(
            id=str(row["id"]),
            provider=str(row["provider"]),
            display_name=str(row.get("display_name") or row["provider"]),
            base_url=str(row["base_url"]).rstrip("/"),
            api_key_secret_ref=row.get("api_key_secret_ref"),
            model_list=tuple(str(m) for m in models),
            enabled=bool(row.get("enabled", True)),
            is_default=bool(row.get("is_default", False)),
            user_id=row.get("user_id"),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialise for the API. Contains no secret, by construction."""
        return {
            "id": self.id,
            "provider": self.provider,
            "display_name": self.display_name,
            "base_url": self.base_url,
            "api_key_secret_ref": self.api_key_secret_ref,
            "model_list": list(self.model_list),
            "enabled": self.enabled,
            "is_default": self.is_default,
        }


@dataclass(slots=True)
class ResolvedProvider:
    """A provider plus its credential, held only for the duration of a call.

    ``__repr__`` is overridden so an accidental log line or traceback cannot
    print the key. The key is reachable only through :meth:`api_key`.
    """

    record: ProviderRecord
    _api_key: str | None = field(default=None, repr=False)

    def __repr__(self) -> str:  # pragma: no cover - defensive, asserted in tests
        return (
            f"ResolvedProvider(id={self.record.id!r}, provider={self.record.provider!r}, "
            f"api_key={redact(self._api_key)})"
        )

    __str__ = __repr__

    def api_key(self) -> str | None:
        return self._api_key

    @property
    def requires_key(self) -> bool:
        """Whether this provider cannot be called without a credential.

        A self-hosted OpenAI-compatible endpoint (vLLM, Ollama, LM Studio) is
        routinely keyless, so ``openai_compatible`` and ``local`` are both
        allowed to run without one. Treating ``openai_compatible`` as
        key-required would make every local model unusable.
        """
        return self.record.provider not in _KEYLESS_KINDS

    def default_model(self) -> str:
        if not self.record.model_list:
            raise ProviderError(
                f"provider {self.record.id!r} has an empty model_list; "
                "add at least one model before using it"
            )
        return self.record.model_list[0]


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


class ProviderRegistry:
    """Selects and resolves providers from ``ai_providers`` rows.

    Selection order for :meth:`default`:

    1. an explicit ``preferred_id`` that is enabled;
    2. the enabled row flagged ``is_default``;
    3. the first enabled row in a stable order (``is_default`` desc, ``id`` asc).

    A disabled provider is never selected implicitly. That is what makes
    ``enabled = false`` in the table mean something.
    """

    def __init__(
        self,
        records: Iterable[ProviderRecord | Mapping[str, Any]] = (),
        *,
        resolver: SecretResolver | None = None,
    ) -> None:
        self._records: dict[str, ProviderRecord] = {}
        self.resolver: SecretResolver = resolver or NullSecretResolver()
        for record in records:
            self.add(record)

    # -- construction ------------------------------------------------------

    def add(self, record: ProviderRecord | Mapping[str, Any]) -> ProviderRecord:
        rec = record if isinstance(record, ProviderRecord) else ProviderRecord.from_row(record)
        self._records[rec.id] = rec
        return rec

    def extend(self, records: Iterable[ProviderRecord | Mapping[str, Any]]) -> None:
        for record in records:
            self.add(record)

    # -- inspection --------------------------------------------------------

    def __len__(self) -> int:
        return len(self._records)

    def __iter__(self):
        return iter(self.sorted())

    def get(self, provider_id: str) -> ProviderRecord | None:
        return self._records.get(provider_id)

    def sorted(self) -> list[ProviderRecord]:
        """Stable ordering: default first, then by id."""
        return sorted(self._records.values(), key=lambda r: (not r.is_default, r.id))

    def enabled(self) -> list[ProviderRecord]:
        return [r for r in self.sorted() if r.enabled]

    def by_kind(self, kind: str) -> list[ProviderRecord]:
        return [r for r in self.sorted() if r.provider == kind]

    def default(self, *, preferred_id: str | None = None) -> ProviderRecord:
        """Pick the provider to use. Raises rather than guessing."""
        if preferred_id:
            rec = self._records.get(preferred_id)
            if rec is None:
                raise ProviderError(f"no provider with id {preferred_id!r}")
            if not rec.enabled:
                raise ProviderError(f"provider {preferred_id!r} is disabled")
            return rec

        candidates = self.enabled()
        if not candidates:
            raise ProviderError(
                "no enabled AI provider is configured; add one to open_trade.ai_providers"
            )
        flagged = [r for r in candidates if r.is_default]
        return (flagged or candidates)[0]

    # -- resolution --------------------------------------------------------

    def resolve(self, provider_id: str | None = None) -> ResolvedProvider:
        """Return the provider with its credential materialised.

        Raises :class:`ProviderAuthError` when a key is required but the
        reference cannot be resolved. The message names the *reference*, never
        the value, so it is safe to surface to an operator.
        """
        record = self.default(preferred_id=provider_id)
        key: str | None = None

        if record.api_key_secret_ref:
            key = self.resolver.resolve(record.api_key_secret_ref)
            if key is None:
                raise ProviderAuthError(
                    f"provider {record.id!r} references secret "
                    f"{record.api_key_secret_ref!r}, which is not present in the secret store"
                )
            if len(key) < _MIN_KEY_LEN:
                raise ProviderAuthError(
                    f"secret {record.api_key_secret_ref!r} for provider {record.id!r} "
                    "is too short to be a real credential"
                )

        resolved = ResolvedProvider(record=record, _api_key=key)
        if resolved.requires_key and key is None:
            raise ProviderAuthError(
                f"provider {record.id!r} ({record.provider}) requires a credential but "
                "api_key_secret_ref is null"
            )
        return resolved

    def adapter(self, provider_id: str | None = None, **kwargs: Any) -> "ProviderAdapter":
        """Resolve a provider and wrap it in the right wire adapter."""
        return adapter_for(self.resolve(provider_id), **kwargs)


# ---------------------------------------------------------------------------
# Adapters
# ---------------------------------------------------------------------------


class ProviderAdapter(Protocol):
    """The narrow surface the runtime needs from a model vendor."""

    name: str

    def list_models(self) -> list[str]: ...

    def chat(
        self,
        *,
        model: str,
        messages: Sequence[Mapping[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 800,
        timeout: float = 30.0,
    ) -> str: ...


class _HttpAdapter:
    """Shared HTTP plumbing: timeouts, error mapping, key redaction."""

    name = "http"

    def __init__(
        self,
        provider: ResolvedProvider,
        *,
        client: httpx.Client | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.provider = provider
        self._client = client
        self._timeout = timeout

    # -- helpers -----------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        raise NotImplementedError

    def _request(
        self,
        method: str,
        url: str,
        *,
        json: Mapping[str, Any] | None = None,
        timeout: float | None = None,
    ) -> httpx.Response:
        headers = self._headers()
        try:
            if self._client is not None:
                response = self._client.request(
                    method, url, headers=headers, json=json, timeout=timeout or self._timeout
                )
            else:
                with httpx.Client(timeout=timeout or self._timeout) as client:
                    response = client.request(method, url, headers=headers, json=json)
        except httpx.HTTPError as exc:
            # ``str(exc)`` from httpx never includes request headers, so the key
            # cannot leak here. We still avoid echoing the URL's query string.
            raise ProviderUnavailable(
                f"{self.provider.record.id}: {type(exc).__name__} calling {url}"
            ) from None

        if response.status_code in (401, 403):
            raise ProviderAuthError(
                f"{self.provider.record.id}: provider rejected the credential "
                f"(HTTP {response.status_code})"
            )
        if response.status_code >= 400:
            body = (response.text or "")[:300]
            raise ProviderUnavailable(
                f"{self.provider.record.id}: HTTP {response.status_code} from {url}: {body}"
            )
        return response

    def _get(self, path: str, *, timeout: float | None = None) -> Any:
        url = f"{self.provider.record.base_url}{path}"
        return self._request("GET", url, timeout=timeout).json()

    def _post(self, path: str, payload: Mapping[str, Any], *, timeout: float | None = None) -> Any:
        url = f"{self.provider.record.base_url}{path}"
        return self._request("POST", url, json=payload, timeout=timeout).json()


class OpenAICompatibleAdapter(_HttpAdapter):
    """OpenAI Chat Completions wire format.

    Covers ``openai``, ``openrouter``, ``openai_compatible``, ``google``,
    ``mistral`` and ``local``. OpenRouter additionally wants attribution
    headers, which it uses for its public leaderboard; they are optional but
    polite, so they are sent when configured.
    """

    name = "openai_compatible"

    def __init__(
        self,
        provider: ResolvedProvider,
        *,
        client: httpx.Client | None = None,
        timeout: float = 30.0,
        app_url: str | None = None,
        app_name: str = "Open Trade",
    ) -> None:
        super().__init__(provider, client=client, timeout=timeout)
        self.app_url = app_url
        self.app_name = app_name

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        key = self.provider.api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        if self.provider.record.provider == "openrouter":
            # OpenRouter attribution. Not a credential.
            headers["X-Title"] = self.app_name
            if self.app_url:
                headers["HTTP-Referer"] = self.app_url
        return headers

    def list_models(self) -> list[str]:
        payload = self._get("/models")
        data = payload.get("data") if isinstance(payload, Mapping) else None
        if not isinstance(data, list):
            raise ProviderUnavailable(
                f"{self.provider.record.id}: unexpected /models payload"
            )
        models: list[str] = []
        for item in data:
            if isinstance(item, Mapping):
                model_id = item.get("id") or item.get("name")
                if model_id:
                    models.append(str(model_id))
        return models

    def chat(
        self,
        *,
        model: str,
        messages: Sequence[Mapping[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 800,
        timeout: float = 30.0,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if self.provider.record.provider == "openrouter":
            configured_models = list(dict.fromkeys(self.provider.record.model_list))
            # Explicitly free-only providers use OpenRouter's own ordered
            # ``models`` fallback array. It advances on model/provider failure,
            # rate limits and per-model quota exhaustion. ``max_price`` makes
            # paid endpoints ineligible; only ``:free`` slugs are listed.
            if configured_models and all(m.endswith(":free") for m in configured_models):
                payload.pop("model")
                payload["models"] = configured_models
                payload["provider"] = {"max_price": {"prompt": 0, "completion": 0}}
        data = self._post("/chat/completions", payload, timeout=timeout)
        try:
            return str(data["choices"][0]["message"]["content"] or "")
        except (KeyError, IndexError, TypeError):
            raise ProviderUnavailable(
                f"{self.provider.record.id}: unexpected chat completion payload"
            ) from None


class AnthropicAdapter(_HttpAdapter):
    """Anthropic Messages API.

    Anthropic differs from OpenAI in three ways that matter here: the key goes
    in ``x-api-key`` rather than ``Authorization``, ``anthropic-version`` is
    mandatory, and the system prompt is a top-level field rather than a message
    with ``role: system``.
    """

    name = "anthropic"
    API_VERSION = "2023-06-01"

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": self.API_VERSION,
        }
        key = self.provider.api_key()
        if key:
            headers["x-api-key"] = key
        return headers

    def list_models(self) -> list[str]:
        payload = self._get("/models")
        data = payload.get("data") if isinstance(payload, Mapping) else None
        if not isinstance(data, list):
            raise ProviderUnavailable(
                f"{self.provider.record.id}: unexpected /models payload"
            )
        return [str(item["id"]) for item in data if isinstance(item, Mapping) and item.get("id")]

    def chat(
        self,
        *,
        model: str,
        messages: Sequence[Mapping[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 800,
        timeout: float = 30.0,
    ) -> str:
        system_parts: list[str] = []
        turns: list[dict[str, str]] = []
        for message in messages:
            role = str(message.get("role", "user"))
            content = str(message.get("content", ""))
            if role == "system":
                system_parts.append(content)
            else:
                turns.append({"role": "assistant" if role == "assistant" else "user", "content": content})

        payload: dict[str, Any] = {
            "model": model,
            "messages": turns or [{"role": "user", "content": ""}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        data = self._post("/messages", payload, timeout=timeout)
        try:
            blocks = data["content"]
            return "".join(str(b.get("text", "")) for b in blocks if isinstance(b, Mapping))
        except (KeyError, TypeError):
            raise ProviderUnavailable(
                f"{self.provider.record.id}: unexpected messages payload"
            ) from None


def adapter_for(
    provider: ResolvedProvider,
    *,
    client: httpx.Client | None = None,
    timeout: float = 30.0,
    app_url: str | None = None,
    app_name: str = "Open Trade",
) -> ProviderAdapter:
    """Return the adapter that speaks this provider's wire format."""
    kind = provider.record.provider
    if kind == "anthropic":
        return AnthropicAdapter(provider, client=client, timeout=timeout)
    if kind in _OPENAI_WIRE:
        return OpenAICompatibleAdapter(
            provider, client=client, timeout=timeout, app_url=app_url, app_name=app_name
        )
    raise ProviderError(f"no adapter for provider kind {kind!r}")
