import json

import httpx
from pydantic import BaseModel, Field, SecretStr

from llm_core import AnthropicClient, AnthropicSettings, strict_json_schema


class Inner(BaseModel):
    note: str | None = Field(None, max_length=10)


class Outer(BaseModel):
    score: float = Field(ge=0, le=1)
    inner: Inner


def walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from walk(item)


def test_strict_schema_drops_constraints_and_closes_objects():
    schema = strict_json_schema(Outer)
    for node in walk(schema):
        assert not {"minimum", "maximum", "maxLength"} & node.keys()
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])


def test_output_schema_is_sent_as_output_config():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "{}"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    settings = AnthropicSettings(_env_file=None, anthropic_api_key=SecretStr("k"))
    http = httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(handler))
    schema = strict_json_schema(Outer)
    client = AnthropicClient(settings=settings, http_client=http)
    client.complete("x", output_schema=schema, effort="low")
    assert seen["body"]["output_config"] == {
        "format": {"type": "json_schema", "schema": schema},
        "effort": "low",
    }
    assert "temperature" not in seen["body"]
