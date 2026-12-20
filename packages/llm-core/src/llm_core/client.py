"""The provider-agnostic client interface."""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from typing import Any

from .pricing import PriceTable
from .tracking import CostTracker
from .types import LLMResponse, Message, Usage

logger = logging.getLogger("llm_core")


class LLMClient(ABC):
    """Base class for LLM providers.

    Subclasses implement `_call`; `complete` adds cost calculation, budget checks and
    logging so every provider reports tokens and USD the same way.
    """

    def __init__(
        self,
        *,
        default_model: str,
        prices: PriceTable | None = None,
        tracker: CostTracker | None = None,
    ) -> None:
        self.default_model = default_model
        self.prices = prices or PriceTable.load()
        self.tracker = tracker

    def complete(
        self,
        messages: str | list[Message],
        *,
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float | None = None,
        tools: list[dict[str, Any]] | None = None,
        output_schema: dict[str, Any] | None = None,
        effort: str | None = None,
        tag: str | None = None,
    ) -> LLMResponse:
        """Run one completion. A plain string is sent as a single user message.

        `output_schema` asks the provider to return JSON that follows this schema (see
        `strict_json_schema`). `effort` ("low" ... "max") trades quality for tokens on models
        that support it. Leave `temperature` unset for Claude 5.5 models, which reject it.
        `tag` is a free-form label (e.g. "classify") for the cost log.
        """
        if isinstance(messages, str):
            messages = [Message(role="user", content=messages)]
        model = model or self.default_model
        if self.tracker is not None:
            self.tracker.check_budget()

        started = time.perf_counter()
        text, usage, stop_reason, content = self._call(
            messages=messages,
            system=system,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            tools=tools,
            output_schema=output_schema,
            effort=effort,
        )
        elapsed_ms = (time.perf_counter() - started) * 1000

        response = LLMResponse(
            text=text,
            model=model,
            usage=usage,
            cost_usd=self.prices.cost(model, usage),
            stop_reason=stop_reason,
            content=content,
        )
        if self.tracker is not None:
            self.tracker.record(response)
        logger.info(
            "llm_call tag=%s model=%s input_tokens=%d output_tokens=%d "
            "cache_read_tokens=%d cache_write_tokens=%d cost_usd=%.6f latency_ms=%.0f",
            tag or "-",
            model,
            usage.input_tokens,
            usage.output_tokens,
            usage.cache_read_tokens,
            usage.cache_write_5m_tokens + usage.cache_write_1h_tokens,
            response.cost_usd,
            elapsed_ms,
            extra={"llm_usage": usage.model_dump(), "cost_usd": response.cost_usd, "tag": tag},
        )
        return response

    @abstractmethod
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
        """Return (text, usage, stop_reason, raw content blocks)."""
