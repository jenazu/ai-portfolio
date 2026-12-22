"""Paths and client construction for this project."""

from __future__ import annotations

from pathlib import Path

from llm_core import AnthropicClient, AnthropicSettings, CostTracker
from shop_core import FakeShop, ShopClient, ShopifyClient, ShopifySettings

PROJECT_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = PROJECT_DIR.parents[1]
ENV_FILES = (REPO_DIR / ".env", PROJECT_DIR / ".env")  # the project's own file wins

BRAND_VOICE_PATH = PROJECT_DIR / "brand-voice.md"
OUTPUT_PATH = PROJECT_DIR / "out" / "content.json"

STORE_NAME = "Harbor & Pine Interiors"
DEFAULT_MODEL = "claude-haiku-5-5"


def make_llm(*, model: str = DEFAULT_MODEL, tracker: CostTracker | None = None) -> AnthropicClient:
    """The system prompt is the same for every product, so it is cached."""
    settings = AnthropicSettings(_env_file=ENV_FILES)
    return AnthropicClient(
        default_model=model, settings=settings, tracker=tracker, cache_system=True
    )


def make_shop(name: str) -> ShopClient:
    """`fake` is the bundled sample catalog; `shopify` is the store configured in `.env`."""
    if name == "fake":
        return FakeShop()
    return ShopifyClient(ShopifySettings(_env_file=ENV_FILES))
