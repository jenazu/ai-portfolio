"""Tell the team about new messages: on the console, and optionally on Telegram."""

from __future__ import annotations

import httpx

from .records import TriageRecord
from .schemas import PRIORITY_ORDER, Priority

ICONS = {Priority.URGENT: "[URGENT]", Priority.HIGH: "[HIGH]"}


def format_alert(record: TriageRecord) -> str:
    """A short plain-text alert. Plain text avoids escaping rules of Markdown modes."""
    r = record.outcome.result
    f = r.fields
    who = record.contact_name or record.message.sender_email
    if f.company:
        who += f" ({f.company})"
    lines = [
        f"{ICONS.get(r.priority, '')} {r.category.value.replace('_', ' ')} | "
        f"{r.priority.value} priority".strip(),
        f"From: {who} <{record.message.sender_email}>",
        f"Summary: {r.summary}",
    ]
    details = [
        f"{label}: {value}"
        for label, value in [
            ("Ref", f.reference_id),
            ("Phone", f.phone),
            ("Amount", f"${f.amount_usd:,.0f}" if f.amount_usd is not None else None),
            ("Deadline", f.deadline.isoformat() if f.deadline else None),
        ]
        if value
    ]
    if details:
        lines.append(" | ".join(details))
    lines.append("Reply needed" if r.needs_reply else "No reply needed")
    return "\n".join(lines)


def at_least(priority: Priority, minimum: Priority) -> bool:
    return PRIORITY_ORDER.index(priority) >= PRIORITY_ORDER.index(minimum)


class ConsoleNotifier:
    name = "console"

    def __init__(self, min_priority: Priority = Priority.LOW) -> None:
        self.min_priority = min_priority

    def notify(self, record: TriageRecord) -> bool:
        if not at_least(record.outcome.result.priority, self.min_priority):
            return False
        print(f"--- {record.message.id} ---\n{format_alert(record)}\n")
        return True


class NotifyError(Exception):
    """A notification could not be delivered."""


class TelegramNotifier:
    """Sends alerts with the Telegram Bot API (sendMessage)."""

    name = "telegram"

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        *,
        min_priority: Priority = Priority.HIGH,
        http: httpx.Client | None = None,
    ) -> None:
        self._url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        self.chat_id = chat_id
        self.min_priority = min_priority
        self._http = http or httpx.Client(timeout=15)

    def notify(self, record: TriageRecord) -> bool:
        if not at_least(record.outcome.result.priority, self.min_priority):
            return False
        resp = self._http.post(
            self._url,
            json={
                "chat_id": self.chat_id,
                "text": format_alert(record),
                "disable_web_page_preview": True,
            },
        )
        if resp.status_code != 200 or not resp.json().get("ok"):
            # The URL holds the bot token, so it is never included in the error.
            raise NotifyError(f"Telegram sendMessage failed ({resp.status_code})")
        return True
