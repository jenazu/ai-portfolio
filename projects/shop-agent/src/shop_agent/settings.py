"""Settings of the API server, read from `.env`."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from .config import DEFAULT_MODEL, ENV_FILES, PROJECT_DIR


class ApiSettings(BaseSettings):
    # Docker Compose passes unset variables as "", which must mean "use the default".
    model_config = SettingsConfigDict(
        env_file=ENV_FILES, env_file_encoding="utf-8", env_ignore_empty=True, extra="ignore"
    )

    # Defaults for `serve --dry-run`, `serve --shop` and `serve --model`.
    dry_run: bool = False
    shop_agent_shop: Literal["fake", "shopify"] = "fake"
    shop_agent_model: str = DEFAULT_MODEL

    # The team's routes need this in the X-API-Key header. Required with a real store.
    shop_agent_api_key: SecretStr | None = None
    shop_agent_db_path: Path = PROJECT_DIR / "data" / "chats.db"

    # Sites that may embed the widget, comma-separated: "https://my-store.myshopify.com".
    shop_agent_origins: str = ""

    # USD. No new model call once a chat, or the server since its start, has spent this much.
    chat_budget_usd: float = Field(default=0.20, gt=0)
    api_budget_usd: float = Field(default=1.00, gt=0)
    chats_per_hour: int = Field(default=20, gt=0, description="New chats from one address.")

    # Each handoff is also posted here as JSON, for example to an n8n webhook.
    handoff_webhook_url: str | None = None
    webhook_secret: SecretStr | None = None
