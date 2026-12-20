"""A small CRM in SQLite: one row per contact, one ticket per triaged message.

It stands in for a real CRM (HubSpot, Pipedrive...) and is the pipeline's system of
record: the unique message id on `tickets` is what makes processing idempotent.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .records import TriageRecord

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (
    email       TEXT PRIMARY KEY,
    name        TEXT,
    company     TEXT,
    phone       TEXT,
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tickets (
    message_id      TEXT PRIMARY KEY,
    contact_email   TEXT NOT NULL REFERENCES contacts(email),
    source          TEXT NOT NULL,
    subject         TEXT,
    category        TEXT NOT NULL,
    priority        TEXT NOT NULL,
    needs_reply     INTEGER NOT NULL,
    summary         TEXT NOT NULL,
    fields_json     TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'open',
    model           TEXT NOT NULL,
    prompt_version  TEXT NOT NULL,
    cost_usd        REAL NOT NULL,
    received_at     TEXT NOT NULL,
    processed_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tickets_priority ON tickets(priority, status);
"""


class SqliteCRM:
    name = "sqlite_crm"

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        # FastAPI runs sync endpoints in a thread pool: share one connection behind a lock.
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock, self._conn:  # commits, or rolls back on error
            yield self._conn

    def has_message(self, message_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM tickets WHERE message_id = ?", (message_id,)
            ).fetchone()
        return row is not None

    def write(self, record: TriageRecord) -> bool:
        """Store the record. Returns False if this message id was already stored."""
        m, r = record.message, record.outcome.result
        f = r.fields
        seen = m.received_at.isoformat()
        with self._tx() as db:
            db.execute(
                """
                INSERT INTO contacts (email, name, company, phone, first_seen, last_seen)
                VALUES (:email, :name, :company, :phone, :seen, :seen)
                ON CONFLICT(email) DO UPDATE SET
                    name = COALESCE(excluded.name, contacts.name),
                    company = COALESCE(excluded.company, contacts.company),
                    phone = COALESCE(excluded.phone, contacts.phone),
                    last_seen = MAX(contacts.last_seen, excluded.last_seen)
                """,
                {
                    "email": m.sender_email.lower(),
                    "name": record.contact_name,
                    "company": f.company,
                    "phone": f.phone,
                    "seen": seen,
                },
            )
            cursor = db.execute(
                """
                INSERT INTO tickets (
                    message_id, contact_email, source, subject, category, priority,
                    needs_reply, summary, fields_json, model, prompt_version, cost_usd,
                    received_at, processed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO NOTHING
                """,
                (
                    m.id,
                    m.sender_email.lower(),
                    m.source.value,
                    m.subject,
                    r.category.value,
                    r.priority.value,
                    int(r.needs_reply),
                    r.summary,
                    f.model_dump_json(exclude_none=True),
                    record.outcome.model,
                    record.outcome.prompt_version,
                    record.outcome.cost_usd,
                    seen,
                    record.processed_at.isoformat(),
                ),
            )
        return cursor.rowcount == 1

    def tickets(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT t.*, c.name AS contact_name, c.company AS contact_company
                FROM tickets t JOIN contacts c ON c.email = t.contact_email
                ORDER BY t.received_at
                """
            ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["fields"] = json.loads(item.pop("fields_json"))
            item["needs_reply"] = bool(item["needs_reply"])
            out.append(item)
        return out

    def contacts(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM contacts ORDER BY email").fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
