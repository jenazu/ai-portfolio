"""Turn a Pydantic model into a JSON schema that Claude's structured outputs accept.

Structured outputs reject numeric and string-length constraints and require
`additionalProperties: false` on every object (see the "Structured outputs schema rules"
page in the Claude docs). Pydantic still enforces the dropped constraints when the
response is validated, so nothing is lost.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

_UNSUPPORTED = {
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "minLength",
    "maxLength",
    "maxItems",
    "uniqueItems",
}


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for `model` with every property required and no extra keys allowed.

    Fields that may be absent should be typed `X | None` so the model can return null.
    """
    return _clean(model.model_json_schema())


def _clean(node: Any) -> Any:
    if isinstance(node, list):
        return [_clean(item) for item in node]
    if not isinstance(node, dict):
        return node
    out = {key: _clean(value) for key, value in node.items() if key not in _UNSUPPORTED}
    if out.get("type") == "object" and "properties" in out:
        out["additionalProperties"] = False
        out["required"] = list(out["properties"])
    return out
