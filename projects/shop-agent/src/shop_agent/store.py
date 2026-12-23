"""Conversation log and handoff queue in SQLite."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, TypeAdapter

from .agent import Turn
from .policies import Citation
from .tools import Handoff
from .trace import mask_emails

HandoffState = Literal["open", "done"]
_CITATIONS = TypeAdapter(list[Citation])

SCHEMA = """
CREATE TABLE IF NOT EXISTS turns (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id        TEXT NOT NULL,
    at             TEXT NOT NULL,
    customer       TEXT NOT NULL,
    reply          TEXT NOT NULL,
    citations_json TEXT NOT NULL,
    tools          TEXT NOT NULL,
    cost_usd       REAL NOT NULL,
    problem        TEXT
);
CREATE INDEX IF NOT EXISTS turns_chat ON turns(chat_id);
CREATE TABLE IF NOT EXISTS handoffs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id      TEXT NOT NULL,
    state        TEXT NOT NULL DEFAULT 'open',
    request_json TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    done_at      TEXT
);
"""


class LoggedTurn(BaseModel):
    """One exchange, with email addresses masked."""

    at: datetime
    customer: str
    reply: str
    citations: list[Citation]
    tools: list[str]
    cost_usd: float
    problem: str | None


class ChatSummary(BaseModel):
    chat_id: str
    started_at: datetime
    turns: int
    handoffs: int
    cost_usd: float
    first_message: str


class QueuedHandoff(BaseModel):
    """One request for the team. The address is kept in full: the team has to answer it."""

    id: int
    chat_id: str
    state: HandoffState
    request: Handoff
    created_at: datetime
    done_at: datetime | None


def _now() -> str:
    return datetime.now(UTC).isoformat()


class ChatStore:
    def __init__(self, path: str | Path) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # FastAPI runs sync endpoints in a thread pool: share one connection behind a lock.
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock, self._conn:  # commits, or rolls back on error
            yield self._conn

    def add_turn(self, chat_id: str, customer: str, turn: Turn) -> None:
        citations = ",".join(citation.model_dump_json() for citation in turn.citations)
        with self._tx() as db:
            db.execute(
                "INSERT INTO turns (chat_id, at, customer, reply, citations_json, tools, "
                "cost_usd, problem) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    chat_id,
                    _now(),
                    mask_emails(customer),
                    mask_emails(turn.reply),
                    f"[{citations}]",
                    " ".join(turn.tools),
                    turn.cost_usd,
                    turn.problem,
                ),
            )

    def chats(self, limit: int = 100) -> list[ChatSummary]:
        """Newest first."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT chat_id, MIN(at) AS started_at, COUNT(*) AS turns,
                       SUM(cost_usd) AS cost_usd,
                       (SELECT customer FROM turns f WHERE f.chat_id = t.chat_id
                        ORDER BY f.id LIMIT 1) AS first_message,
                       (SELECT COUNT(*) FROM handoffs h WHERE h.chat_id = t.chat_id) AS handoffs
                FROM turns t GROUP BY chat_id ORDER BY MIN(id) DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [ChatSummary(**dict(row)) for row in rows]

    def turns(self, chat_id: str) -> list[LoggedTurn]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM turns WHERE chat_id = ? ORDER BY id", (chat_id,)
            ).fetchall()
        return [
            LoggedTurn.model_validate(
                {
                    **{name: row[name] for name in ("at", "customer", "reply", "cost_usd")},
                    "problem": row["problem"],
                    "tools": row["tools"].split(),
                    "citations": _CITATIONS.validate_json(row["citations_json"]),
                }
            )
            for row in rows
        ]

    def add_handoff(self, chat_id: str, request: Handoff) -> QueuedHandoff:
        with self._tx() as db:
            cursor = db.execute(
                "INSERT INTO handoffs (chat_id, request_json, created_at) VALUES (?, ?, ?)",
                (chat_id, request.model_dump_json(), _now()),
            )
            row = db.execute("SELECT * FROM handoffs WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return _handoff(row)

    def handoffs(self, state: HandoffState | None = None) -> list[QueuedHandoff]:
        """Oldest first: the customer who has waited longest is on top."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM handoffs WHERE ? IS NULL OR state = ? ORDER BY id", (state, state)
            ).fetchall()
        return [_handoff(row) for row in rows]

    def finish_handoff(self, handoff_id: int) -> QueuedHandoff | None:
        """Mark it done. Doing so twice keeps the first time."""
        with self._tx() as db:
            db.execute(
                "UPDATE handoffs SET state = 'done', done_at = ? WHERE id = ? AND state = 'open'",
                (_now(), handoff_id),
            )
            row = db.execute("SELECT * FROM handoffs WHERE id = ?", (handoff_id,)).fetchone()
        return _handoff(row) if row else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def _handoff(row: sqlite3.Row) -> QueuedHandoff:
    return QueuedHandoff(
        id=row["id"],
        chat_id=row["chat_id"],
        state=row["state"],
        request=Handoff.model_validate_json(row["request_json"]),
        created_at=row["created_at"],
        done_at=row["done_at"],
    )
