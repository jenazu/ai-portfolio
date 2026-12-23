"""A fake model that follows three fixed rules, to try the chat without an API key."""

from __future__ import annotations

import json
import re
from typing import Any

from llm_core import CostTracker, FakeLLM, Message


def rule_llm(tracker: CostTracker | None = None) -> FakeLLM:
    """An email with "cancel", "return" or "refund" goes to the team; an email with an order
    number looks up the order; anything else searches the products."""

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
        if email and (wish := re.search(r"cancel|return|refund", content, re.IGNORECASE)):
            cancel = wish[0].lower() == "cancel"
            name = "handoff_to_human"
            arguments = {
                "reason": "change_or_cancel_order" if cancel else "return_or_refund",
                "summary": f"(dry run) {content}",
                "contact_email": email[0],
                "order_number": number[0] if number else None,
            }
        elif email and number:
            name, arguments = "find_order", {"order_number": number[0], "email": email[0]}
        else:
            name, arguments = "search_products", {"query": content, "max_price_usd": None}
        tool_id = f"toolu_{len(messages)}"
        return [{"type": "tool_use", "id": tool_id, "name": name, "input": arguments}]

    return FakeLLM(respond, tracker=tracker)
