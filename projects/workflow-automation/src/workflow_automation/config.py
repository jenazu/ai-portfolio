"""Paths and LLM client construction for this project."""

from __future__ import annotations

from pathlib import Path

from llm_core import AnthropicClient, AnthropicSettings, CostTracker

PROJECT_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = PROJECT_DIR.parents[1]

# Haiku handles classification and extraction; see CLAUDE.md for the agreed model split.
DEFAULT_MODEL = "claude-haiku-5-5"


def make_client(*, model: str = DEFAULT_MODEL, tracker: CostTracker | None = None):
    """Anthropic client reading the key from this project's `.env` (or the repo root's)."""
    settings = AnthropicSettings(_env_file=(REPO_DIR / ".env", PROJECT_DIR / ".env"))
    return AnthropicClient(default_model=model, settings=settings, tracker=tracker)
