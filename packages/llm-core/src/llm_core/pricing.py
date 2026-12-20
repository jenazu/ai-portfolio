"""Model prices and per-call cost calculation."""

from __future__ import annotations

import tomllib
from importlib import resources
from pathlib import Path

from pydantic import BaseModel

from .errors import UnknownModelError
from .types import Usage

_PER_MTOK = 1_000_000


class Rates(BaseModel):
    """USD per million tokens for each token category."""

    input: float
    output: float
    cache_write_5m: float
    cache_write_1h: float
    cache_read: float


class ModelPrice(Rates):
    long_context_threshold: int | None = None
    long_context: Rates | None = None

    def rates_for(self, prompt_tokens: int) -> Rates:
        if (
            self.long_context is not None
            and self.long_context_threshold is not None
            and prompt_tokens > self.long_context_threshold
        ):
            return self.long_context
        return self


class PriceTable(BaseModel):
    verified: str
    models: dict[str, ModelPrice]

    @classmethod
    def load(cls, path: str | Path | None = None) -> PriceTable:
        """Load prices from a TOML file; defaults to the bundled `pricing.toml`."""
        if path is None:
            data = resources.files("llm_core").joinpath("pricing.toml").read_bytes()
        else:
            data = Path(path).read_bytes()
        return cls.model_validate(tomllib.loads(data.decode("utf-8")))

    def cost(self, model: str, usage: Usage) -> float:
        """USD cost of one call."""
        try:
            price = self.models[model]
        except KeyError:
            known = ", ".join(sorted(self.models))
            raise UnknownModelError(f"No price for model {model!r}. Known: {known}") from None
        r = price.rates_for(usage.prompt_tokens)
        total = (
            usage.input_tokens * r.input
            + usage.output_tokens * r.output
            + usage.cache_write_5m_tokens * r.cache_write_5m
            + usage.cache_write_1h_tokens * r.cache_write_1h
            + usage.cache_read_tokens * r.cache_read
        )
        return total / _PER_MTOK
