from __future__ import annotations

import json

import httpx

import pytest
from open_trade_agents import OpenAICompatibleAdapter, ProviderUnavailable, fetch_openrouter_free_models
from open_trade_agents.providers import ProviderRecord, ResolvedProvider


def test_fetch_openrouter_free_models_filters_paid_and_duplicate_models():
    payload = {
        "data": [
            {"id": "vendor/paid-model"},
            {"id": "vendor/free-model:free"},
            {"id": "vendor/free-model:free"},
            {"id": "vendor/other-free:free"},
            {"id": "vendor/priced-zero-router"},
            {"id": ""},
        ]
    }
    client = httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=payload)))
    try:
        assert fetch_openrouter_free_models(client=client) == [
            "vendor/free-model:free",
            "vendor/other-free:free",
        ]
    finally:
        client.close()


def test_fetch_openrouter_free_models_maps_http_failure_without_secret():
    client = httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(429, text="rate limited")))
    try:
        with pytest.raises(ProviderUnavailable):
            fetch_openrouter_free_models(client=client)
    finally:
        client.close()


def test_openrouter_all_free_models_use_ordered_models_and_zero_price_ceiling():
    captured: dict = {}

    def respond(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    models = ["vendor/a:free", "vendor/b:free", "vendor/c:free"]
    record = ProviderRecord(
        id="openrouter-free",
        provider="openrouter",
        display_name="OpenRouter Free",
        base_url="https://openrouter.ai/api/v1",
        api_key_secret_ref="OPENROUTER_API_KEY",
        model_list=tuple(models),
    )
    client = httpx.Client(transport=httpx.MockTransport(respond))
    adapter = OpenAICompatibleAdapter(ResolvedProvider(record=record, _api_key="x" * 32), client=client)
    try:
        assert adapter.chat(model=models[0], messages=[{"role": "user", "content": "test"}]) == "ok"
    finally:
        client.close()

    assert "model" not in captured
    assert captured["models"] == models
    assert captured["provider"] == {"max_price": {"prompt": 0, "completion": 0}}


def test_openrouter_mixed_or_paid_models_do_not_enable_free_only_routing():
    captured: dict = {}

    def respond(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    record = ProviderRecord(
        id="openrouter",
        provider="openrouter",
        display_name="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        model_list=("vendor/free:free", "vendor/paid"),
    )
    client = httpx.Client(transport=httpx.MockTransport(respond))
    adapter = OpenAICompatibleAdapter(ResolvedProvider(record=record, _api_key="x" * 32), client=client)
    try:
        adapter.chat(model="vendor/free:free", messages=[])
    finally:
        client.close()
    assert captured["model"] == "vendor/free:free"
    assert "models" not in captured
    assert "provider" not in captured
