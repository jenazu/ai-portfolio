"""A fake model that follows two fixed rules, to try the chat without an API key."""

from __future__ import annotations

import json
import re
from typing import Any

from llm_core import CostTracker, FakeLLM, Message


def rule_llm(tracker: CostTracker | None = None) -> FakeLLM:
    """An order number and an email look up the order; anything else searches the products."""

    def respond(messages: list[Message], system: str | None) -> str | list[dict[str, Any]]:
        content = messages[-1].content
        if not isinstance(content, str):
            result = content[0]["content"]
            return json.dumps(
                {
                    "reply": f"(dry run) The tool said: {result}",
                    "citations": [],
                    "says_passed_on": False,
                }
            )
        email = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", content)
        number = re.search(r"#?\d{4,}", content)
        if email and number:
            name, arguments = "find_order", {"order_number": number[0], "email": email[0]}
        else:
            name, arguments = "search_products", {"query": content, "max_price_usd": None}
        tool_id = f"toolu_{len(messages)}"
        return [{"type": "tool_use", "id": tool_id, "name": name, "input": arguments}]

    return FakeLLM(respond, tracker=tracker)
