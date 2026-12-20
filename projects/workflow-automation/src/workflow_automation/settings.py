"""Where results go, read from `.env`. Everything beyond SQLite and the console is opt-in."""

from __future__ import annotations

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from .config import PROJECT_DIR, REPO_DIR
from .schemas import Priority


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_DIR / ".env", PROJECT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    crm_db_path: Path = PROJECT_DIR / "data" / "crm.db"
    console_min_priority: Priority = Priority.LOW

    # Google Sheets: set both to enable. Share the sheet with the service account's email.
    google_sheets_spreadsheet_id: str | None = None
    google_sheets_worksheet: str = "Triage"
    google_service_account_file: Path | None = None

    # Telegram: set both to enable.
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    telegram_min_priority: Priority = Priority.HIGH

    @property
    def sheets_enabled(self) -> bool:
        return bool(self.google_sheets_spreadsheet_id and self.google_service_account_file)

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)
