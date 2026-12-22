"""An offline stand-in for a real provider, for tests and demos without an API key."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .client import LLMClient
from .pricing import PriceTable
from .tracking import CostTracker
from .types import Message, Usage

Reply = str | list[dict[str, Any]]
Responder = Callable[[list[Message], str | None], Reply]


@dataclass
class FakeCall:
    messages: list[Message]
    system: str | None
    model: str
    tools: list[dict[str, Any]] | None
    output_schema: dict[str, Any] | None = None


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class FakeLLM(LLMClient):
    """Returns scripted replies and records every call.

    `responses` is either a list of replies returned in order, or a function
    `(messages, system) -> reply`. A reply is a string, or a list of content blocks to script
    a tool call: `[{"type": "tool_use", "id": "1", "name": "...", "input": {...}}]`.
    Token counts are estimated (about 4 characters per token) and priced with the real price
    table, so cost logs look realistic.
    """

    def __init__(
        self,
        responses: list[Reply] | Responder,
        *,
        default_model: str = "claude-haiku-5-5",
        prices: PriceTable | None = None,
        tracker: CostTracker | None = None,
    ) -> None:
        super().__init__(default_model=default_model, prices=prices, tracker=tracker)
        self._responses = responses
        self._index = 0
        self.calls: list[FakeCall] = []

    def _call(
        self,
        *,
        messages: list[Message],
        system: str | None,
        model: str,
        max_tokens: int,
        temperature: float | None,
        tools: list[dict[str, Any]] | None,
        output_schema: dict[str, Any] | None,
        effort: str | None,
    ) -> tuple[str, Usage, str | None, list[dict[str, Any]]]:
        self.calls.append(
            FakeCall(
                messages=messages,
                system=system,
                model=model,
                tools=tools,
                output_schema=output_schema,
            )
        )
        if callable(self._responses):
            reply = self._responses(messages, system)
        else:
            if self._index >= len(self._responses):
                raise IndexError("FakeLLM ran out of scripted responses")
            reply = self._responses[self._index]
            self._index += 1

        content = [{"type": "text", "text": reply}] if isinstance(reply, str) else reply
        text = "".join(block["text"] for block in content if block["type"] == "text")
        wants_tool = any(block["type"] == "tool_use" for block in content)

        prompt = (system or "") + "".join(str(m.content) for m in messages)
        output = reply if isinstance(reply, str) else str(reply)
        usage = Usage(input_tokens=_estimate_tokens(prompt), output_tokens=_estimate_tokens(output))
        return text, usage, "tool_use" if wants_tool else "end_turn", content
