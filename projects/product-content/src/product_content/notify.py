"""Tell the team about proposals that a webhook created: on the console or on Telegram."""

from __future__ import annotations

import logging
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)


class Notifier(Protocol):
    def notify(self, text: str) -> None:
        """Send one message. A failure is logged, never raised: the proposal is saved."""


class ConsoleNotifier:
    def notify(self, text: str) -> None:
        print(f"--- notice ---\n{text}\n", flush=True)


class TelegramNotifier:
    """Sends plain text with the Telegram Bot API, so store text needs no escaping."""

    def __init__(self, bot_token: str, chat_id: str, *, http: httpx.Client | None = None) -> None:
        self._url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        self._chat_id = chat_id
        self._http = http or httpx.Client(timeout=15)

    def notify(self, text: str) -> None:
        # The URL holds the bot token, so log neither the URL nor the exception text.
        try:
            resp = self._http.post(self._url, json={"chat_id": self._chat_id, "text": text})
        except httpx.HTTPError as exc:
            logger.error("telegram notice failed: %s", type(exc).__name__)
            return
        if resp.status_code != 200:
            logger.error("telegram notice failed: HTTP %d", resp.status_code)
