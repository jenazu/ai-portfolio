"""A JSONL trace of every chat: what was asked, which tools ran and what it cost."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any

_EMAIL = re.compile(r"([\w.+-])[\w.+-]*(@[\w-]+(?:\.[\w-]+)+)")


class Trace:
    """Appends one JSON object per event. Email addresses are masked: a log is read by more
    people than the order system."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = Lock()
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, session: str, event: str, **data: Any) -> None:
        entry = {"at": datetime.now(UTC).isoformat(timespec="milliseconds"), "session": session}
        line = json.dumps(entry | {"event": event} | data, ensure_ascii=False, default=str)
        with self._lock, self.path.open("a", encoding="utf-8") as file:
            file.write(mask_emails(line) + "\n")


def mask_emails(text: str) -> str:
    return _EMAIL.sub(r"\1***\2", text)
