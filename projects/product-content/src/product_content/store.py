"""Proposals and webhook deliveries in SQLite. This is the record; the metafield is a copy."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, computed_field

from shop_core import Product, ProductUpdate

from .publish import build_update
from .schemas import GeneratedContent, ProposalState

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id    TEXT NOT NULL,
    state         TEXT NOT NULL,
    product_json  TEXT NOT NULL,
    result_json   TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    decided_at    TEXT,
    reason        TEXT
);
CREATE INDEX IF NOT EXISTS proposals_product ON proposals(product_id, state);
CREATE TABLE IF NOT EXISTS deliveries (
    webhook_id    TEXT PRIMARY KEY,
    product_id    TEXT NOT NULL,
    state         TEXT NOT NULL DEFAULT 'pending',
    error         TEXT,
    received_at   TEXT NOT NULL
);
"""


class Proposal(BaseModel):
    """Generated content for one product, and what a person decided about it."""

    id: int
    state: ProposalState
    product: Product  # as it was when the content was written
    result: GeneratedContent
    created_at: datetime
    decided_at: datetime | None = None
    reason: str | None = None

    @computed_field
    @property
    def update(self) -> ProductUpdate | None:
        """Exactly what approval writes to the store."""
        return build_update(self.product, self.result.content) if self.result.content else None


def _now() -> str:
    return datetime.now(UTC).isoformat()


class ProposalStore:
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

    # --- Proposals ---

    def add(self, product: Product, result: GeneratedContent) -> Proposal:
        """Save a proposal. It replaces an undecided one for the same product."""
        state = "needs_input" if result.content is None else "pending"
        with self._tx() as db:
            db.execute(
                "UPDATE proposals SET state = 'superseded', decided_at = ? "
                "WHERE product_id = ? AND state IN ('pending', 'needs_input')",
                (_now(), product.id),
            )
            cursor = db.execute(
                "INSERT INTO proposals (product_id, state, product_json, result_json, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (product.id, state, product.model_dump_json(), result.model_dump_json(), _now()),
            )
            return self._get(db, cursor.lastrowid)

    def get(self, proposal_id: int) -> Proposal | None:
        with self._lock:
            return self._get(self._conn, proposal_id)

    def proposals(self, state: ProposalState | None = None) -> list[Proposal]:
        """Newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM proposals WHERE ? IS NULL OR state = ? ORDER BY id DESC",
                (state, state),
            ).fetchall()
        return [_proposal(row) for row in rows]

    def move(
        self,
        proposal_id: int,
        *,
        from_states: tuple[ProposalState, ...],
        to: ProposalState,
        reason: str | None = None,
    ) -> bool:
        """Change the state in one atomic step. False if it was not in `from_states`."""
        decided_at = _now() if to in ("approved", "rejected") else None
        marks = ", ".join("?" * len(from_states))
        with self._tx() as db:
            cursor = db.execute(
                f"UPDATE proposals SET state = ?, decided_at = ?, reason = ? "
                f"WHERE id = ? AND state IN ({marks})",
                (to, decided_at, reason, proposal_id, *from_states),
            )
        return cursor.rowcount == 1

    def release_interrupted(self) -> None:
        """Reopen approvals that a crash cut off. Call at startup only."""
        with self._tx() as db:
            db.execute("UPDATE proposals SET state = 'pending' WHERE state = 'applying'")

    @staticmethod
    def _get(db: sqlite3.Connection, proposal_id: int | None) -> Proposal | None:
        row = db.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        return _proposal(row) if row else None

    # --- Webhook deliveries ---

    def add_delivery(self, webhook_id: str, product_id: str) -> bool:
        """Record a delivery. False if this id was already recorded."""
        with self._tx() as db:
            cursor = db.execute(
                "INSERT INTO deliveries (webhook_id, product_id, received_at) VALUES (?, ?, ?) "
                "ON CONFLICT(webhook_id) DO NOTHING",
                (webhook_id, product_id, _now()),
            )
        return cursor.rowcount == 1

    def finish_delivery(self, webhook_id: str, error: str | None = None) -> None:
        with self._tx() as db:
            db.execute(
                "UPDATE deliveries SET state = ?, error = ? WHERE webhook_id = ?",
                ("failed" if error else "done", error, webhook_id),
            )

    def pending_deliveries(self) -> list[tuple[str, str]]:
        """(webhook id, product id) of deliveries accepted but not finished."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT webhook_id, product_id FROM deliveries WHERE state = 'pending' "
                "ORDER BY received_at"
            ).fetchall()
        return [tuple(row) for row in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def _proposal(row: sqlite3.Row) -> Proposal:
    return Proposal(
        id=row["id"],
        state=row["state"],
        product=Product.model_validate_json(row["product_json"]),
        result=GeneratedContent.model_validate_json(row["result_json"]),
        created_at=row["created_at"],
        decided_at=row["decided_at"],
        reason=row["reason"],
    )
