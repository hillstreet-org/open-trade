"""Secret-ref resolution must fall back to the conventional env name.

Provider rows carry refs like ``AI_PROVIDER_OPENROUTER_902C22`` generated at
key-store time. On deployments without the Postgres secret-store function,
resolution falls back to the environment — but operators set the conventional
``OPENROUTER_API_KEY`` there, not the generated ref name. The resolver must
try the generated ref first, then the conventional name for that provider.
"""

from app.services.agent_layer import DatabaseSecretResolver


class _NoDb:
    def execute(self, *args, **kwargs):
        raise RuntimeError("no such function")


def test_resolver_falls_back_to_conventional_openrouter_env(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-value-openrouter-0001")
    monkeypatch.delenv("AI_PROVIDER_OPENROUTER_902C22", raising=False)
    resolver = DatabaseSecretResolver(_NoDb())
    assert resolver.resolve("AI_PROVIDER_OPENROUTER_902C22") == "test-value-openrouter-0001"


def test_resolver_prefers_exact_ref_over_alias(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-value-conventional-01")
    monkeypatch.setenv("AI_PROVIDER_OPENROUTER_902C22", "test-value-exact-ref-00001")
    resolver = DatabaseSecretResolver(_NoDb())
    assert resolver.resolve("AI_PROVIDER_OPENROUTER_902C22") == "test-value-exact-ref-00001"


def test_resolver_returns_none_when_nothing_set(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("AI_PROVIDER_OPENROUTER_902C22", raising=False)
    resolver = DatabaseSecretResolver(_NoDb())
    assert resolver.resolve("AI_PROVIDER_OPENROUTER_902C22") is None
