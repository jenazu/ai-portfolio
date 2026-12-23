"""Paths, names and client construction for this project."""

from __future__ import annotations

from pathlib import Path

from llm_core import AnthropicClient, AnthropicSettings, CostTracker

PROJECT_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = PROJECT_DIR.parents[1]
ENV_FILES = (REPO_DIR / ".env", PROJECT_DIR / ".env")  # the project's own file wins

POLICIES_DIR = PROJECT_DIR / "policies"
TRACE_PATH = PROJECT_DIR / "logs" / "chat.jsonl"
EVAL_DIR = PROJECT_DIR / "out" / "eval"

STORE_NAME = "Harbor & Pine Interiors"
DEFAULT_MODEL = "claude-sonnet-5-6"


def make_llm(*, model: str = DEFAULT_MODEL, tracker: CostTracker | None = None) -> AnthropicClient:
    """The prompt and the policies are shared by all chats, and a chat resends its history with
    every call, so both are cached."""
    return AnthropicClient(
        default_model=model,
        settings=AnthropicSettings(_env_file=ENV_FILES),
        tracker=tracker,
        cache_system=True,
        cache_messages=True,
    )
