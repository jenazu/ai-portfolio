"""Provider-neutral request and response types."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class Message(BaseModel):
    """One conversation turn. `content` is plain text or provider-native content blocks."""

    role: Literal["user", "assistant"]
    content: str | list[dict[str, Any]]


class Usage(BaseModel):
    """Token counts for one call, as reported by the provider."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_5m_tokens: int = 0
    cache_write_1h_tokens: int = 0
    cache_read_tokens: int = 0

    @property
    def prompt_tokens(self) -> int:
        """All input tokens of the request: uncached, cache writes and cache reads."""
        return (
            self.input_tokens
            + self.cache_write_5m_tokens
            + self.cache_write_1h_tokens
            + self.cache_read_tokens
        )

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            **{name: getattr(self, name) + getattr(other, name) for name in Usage.model_fields}
        )


class LLMResponse(BaseModel):
    """Result of one completion call, including its cost."""

    text: str
    model: str
    usage: Usage
    cost_usd: float
    stop_reason: str | None = None
    content: list[dict[str, Any]] = Field(
        default_factory=list, description="Raw provider content blocks (e.g. tool_use)."
    )
