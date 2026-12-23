import json

import httpx
import pytest
from pydantic import SecretStr

from llm_core import AnthropicClient, AnthropicSettings, LLMConfigError, LLMError
from llm_core.anthropic_client import parse_usage

API_RESPONSE = {
    "id": "msg_1",
    "type": "message",
    "role": "assistant",
    "model": "claude-haiku-5-5",
    "content": [{"type": "text", "text": "Hello"}, {"type": "text", "text": " there"}],
    "stop_reason": "end_turn",
    "usage": {
        "input_tokens": 1_000,
        "output_tokens": 200,
        "cache_creation_input_tokens": 300,
        "cache_creation": {"ephemeral_5m_input_tokens": 100, "ephemeral_1h_input_tokens": 200},
        "cache_read_input_tokens": 400,
    },
}


def make_client(handler, *, retries: int = 0, **options) -> AnthropicClient:
    settings = AnthropicSettings(
        _env_file=None,
        anthropic_api_key=SecretStr("test-key"),
        anthropic_max_retries=retries,
    )
    http = httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(handler))
    return AnthropicClient(settings=settings, http_client=http, **options)


def test_request_shape_and_response_parsing():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=API_RESPONSE)

    resp = make_client(handler).complete("Hi", system="sys", max_tokens=50, temperature=0)

    assert seen["url"] == "https://api.test/v1/messages"
    assert seen["headers"]["authorization"] == "Bearer test-key"
    assert seen["headers"]["anthropic-version"] == "2026-10-21"
    assert seen["body"] == {
        "model": "claude-haiku-5-5",
        "max_tokens": 50,
        "messages": [{"role": "user", "content": "Hi"}],
        "system": "sys",
        "temperature": 0,
    }
    assert resp.text == "Hello there"
    assert resp.stop_reason == "end_turn"
    expected = (1_000 * 0.10 + 200 * 0.50 + 100 * 0.125 + 200 * 0.20 + 400 * 0.01) / 1_000_000
    assert resp.cost_usd == pytest.approx(expected)


def test_cache_system_marks_the_system_prompt():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json=API_RESPONSE)

    make_client(handler, cache_system=True).complete("Hi", system="sys")
    cache = {"type": "ephemeral"}
    assert seen["system"] == [{"type": "text", "text": "sys", "cache_control": cache}]


def test_cache_messages_uses_automatic_caching():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json=API_RESPONSE)

    make_client(handler, cache_messages=True).complete("Hi", system="sys")
    assert seen["cache_control"] == {"type": "ephemeral"}
    assert seen["system"] == "sys"


@pytest.mark.parametrize(("stop_reason", "calls"), [("tool_use", 1), ("max_tokens", 0)])
def test_tool_calls_only_when_the_model_waits_for_them(stop_reason, calls):
    call = {"type": "tool_use", "id": "toolu_1", "name": "look", "input": {"q": "x"}}
    thinking = {"type": "thinking", "thinking": "", "signature": "abc"}
    data = {**API_RESPONSE, "content": [thinking, call], "stop_reason": stop_reason}
    resp = make_client(lambda request: httpx.Response(200, json=data)).complete("Hi", tools=[{}])
    assert len(resp.tool_calls) == calls
    assert resp.content == [thinking, call]  # to be sent back unchanged


def test_parse_usage_without_ttl_breakdown_treats_writes_as_5m():
    usage = parse_usage({"input_tokens": 5, "output_tokens": 1, "cache_creation_input_tokens": 7})
    assert usage.cache_write_5m_tokens == 7
    assert usage.cache_write_1h_tokens == 0


def test_retries_then_succeeds(monkeypatch):
    monkeypatch.setattr("llm_core.anthropic_client.time.sleep", lambda s: None)
    statuses = iter([529, 429, 200])

    def handler(request):
        status = next(statuses)
        return httpx.Response(status, json=API_RESPONSE if status == 200 else {})

    assert make_client(handler, retries=2).complete("Hi").text == "Hello there"


def test_non_retryable_error_raises_with_message():
    def handler(request):
        error = {"type": "invalid_request_error", "message": "bad"}
        return httpx.Response(400, json={"type": "error", "error": error})

    with pytest.raises(LLMError, match="400: bad"):
        make_client(handler, retries=3).complete("Hi")


def test_missing_api_key():
    for key in (None, "", " "):  # an unfilled line in .env gives ""
        with pytest.raises(LLMConfigError):
            AnthropicClient(settings=AnthropicSettings(_env_file=None, anthropic_api_key=key))
