"""Anthropic Messages API client over plain httpx."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from .client import LLMClient
from .errors import LLMConfigError, LLMError
from .pricing import PriceTable
from .settings import AnthropicSettings
from .tracking import CostTracker
from .types import Message, Usage

logger = logging.getLogger("llm_core")

# 429 rate limit, 5xx server errors, 529 overloaded.
_RETRYABLE = {429, 500, 502, 503, 504, 529}


class AnthropicClient(LLMClient):
    def __init__(
        self,
        *,
        default_model: str = "claude-haiku-5-5",
        settings: AnthropicSettings | None = None,
        prices: PriceTable | None = None,
        tracker: CostTracker | None = None,
        http_client: httpx.Client | None = None,
        cache_system: bool = False,
        cache_messages: bool = False,
    ) -> None:
        """`cache_system` caches the system prompt for 5 minutes: worth it when several calls
        share one. The API ignores it for prompts under the model's minimum length.
        `cache_messages` also caches the conversation so far, for tool loops and chats that
        resend it with every call."""
        super().__init__(default_model=default_model, prices=prices, tracker=tracker)
        self.settings = settings or AnthropicSettings()
        self._cache_system = cache_system
        self._cache_messages = cache_messages
        key = self.settings.anthropic_api_key
        if key is None or not key.get_secret_value().strip():  # "" is an unfilled .env line
            raise LLMConfigError("ANTHROPIC_API_KEY is not set (add it to .env)")
        self._http = http_client or httpx.Client(
            base_url=self.settings.anthropic_base_url,
            timeout=self.settings.anthropic_timeout_s,
        )
        self._headers = {
            "Authorization": f"Bearer {key.get_secret_value()}",
            "anthropic-version": self.settings.anthropic_version,
            "content-type": "application/json",
        }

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
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [m.model_dump() for m in messages],
        }
        if system:
            body["system"] = system
            if self._cache_system:
                cache = {"type": "ephemeral"}
                body["system"] = [{"type": "text", "text": system, "cache_control": cache}]
        if self._cache_messages:
            body["cache_control"] = {"type": "ephemeral"}
        if temperature is not None:
            body["temperature"] = temperature
        if tools:
            body["tools"] = tools
        output_config: dict[str, Any] = {}
        if output_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": output_schema}
        if effort is not None:
            output_config["effort"] = effort
        if output_config:
            body["output_config"] = output_config

        data = self._post("/v1/messages", body)
        content: list[dict[str, Any]] = data.get("content", [])
        text = "".join(block.get("text", "") for block in content if block.get("type") == "text")
        return text, parse_usage(data.get("usage", {})), data.get("stop_reason"), content

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        attempts = self.settings.anthropic_max_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                resp = self._http.post(path, json=body, headers=self._headers)
            except httpx.TransportError as exc:
                if attempt == attempts:
                    raise LLMError(f"Network error calling Anthropic: {exc}") from exc
                self._sleep(attempt, None)
                continue
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code in _RETRYABLE and attempt < attempts:
                logger.warning(
                    "anthropic status=%d attempt=%d, retrying", resp.status_code, attempt
                )
                self._sleep(attempt, resp.headers.get("retry-after"))
                continue
            raise LLMError(f"Anthropic API error {resp.status_code}: {_error_message(resp)}")
        raise AssertionError("unreachable")

    @staticmethod
    def _sleep(attempt: int, retry_after: str | None) -> None:
        try:
            delay = float(retry_after) if retry_after else 2 ** (attempt - 1)
        except ValueError:
            delay = 2 ** (attempt - 1)
        time.sleep(min(delay, 30.0))

    def close(self) -> None:
        self._http.close()


def parse_usage(raw: dict[str, Any]) -> Usage:
    """Map the API's `usage` object onto `Usage`, splitting cache writes by TTL."""
    cache_write_total = raw.get("cache_creation_input_tokens") or 0
    breakdown = raw.get("cache_creation") or {}
    write_1h = breakdown.get("ephemeral_1h_input_tokens") or 0
    write_5m = breakdown.get("ephemeral_5m_input_tokens")
    if write_5m is None:  # no breakdown reported: treat all writes as 5-minute
        write_5m = cache_write_total - write_1h
    return Usage(
        input_tokens=raw.get("input_tokens") or 0,
        output_tokens=raw.get("output_tokens") or 0,
        cache_write_5m_tokens=write_5m,
        cache_write_1h_tokens=write_1h,
        cache_read_tokens=raw.get("cache_read_input_tokens") or 0,
    )


def _error_message(resp: httpx.Response) -> str:
    try:
        return resp.json()["error"]["message"]
    except Exception:
        return resp.text[:500]
