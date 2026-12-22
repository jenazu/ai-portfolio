"""Settings of the API server, read from `.env`."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from .config import ENV_FILES, PROJECT_DIR


class ApiSettings(BaseSettings):
    # Docker Compose passes unset variables as "", which must mean "use the default".
    model_config = SettingsConfigDict(
        env_file=ENV_FILES, env_file_encoding="utf-8", env_ignore_empty=True, extra="ignore"
    )

    # Defaults for `serve --dry-run` and `serve --shop`.
    dry_run: bool = False
    product_content_shop: Literal["fake", "shopify"] = "fake"

    # Callers send this in the X-API-Key header. Required with a real store.
    product_content_api_key: SecretStr | None = None
    product_content_db_path: Path = PROJECT_DIR / "data" / "proposals.db"
    # The API refuses new LLM calls once the server has spent this much (USD) since start.
    api_budget_usd: float = 1.00

    # Telegram: set both to enable.
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
