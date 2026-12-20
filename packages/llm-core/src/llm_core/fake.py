"""An offline stand-in for a real provider, for tests and demos without an API key."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .client import LLMClient
from .pricing import PriceTable
from .tracking import CostTracker
from .types import Message, Usage

Responder = Callable[[list[Message], str | None], str]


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

    `responses` is either a list of strings returned in order, or a function
    `(messages, system) -> str`. Token counts are estimated (about 4 characters per
    token) and priced with the real price table, so cost logs look realistic.
    """

    def __init__(
        self,
        responses: list[str] | Responder,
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
            text = self._responses(messages, system)
        else:
            if self._index >= len(self._responses):
                raise IndexError("FakeLLM ran out of scripted responses")
            text = self._responses[self._index]
            self._index += 1

        prompt = (system or "") + "".join(str(m.content) for m in messages)
        usage = Usage(input_tokens=_estimate_tokens(prompt), output_tokens=_estimate_tokens(text))
        return text, usage, "end_turn", [{"type": "text", "text": text}]
