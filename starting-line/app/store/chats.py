"""Questions the PM asked over the material, with the cited answers."""
from __future__ import annotations

import json
import sqlite3

from .. import clock
from ..db import one, rows


def _shape(row: dict | None) -> dict | None:
    if row:
        row["answer"] = json.loads(row["answer"])
    return row


def add(conn: sqlite3.Connection, question: str, answer: list[dict], *, removed_count: int = 0, context_note: str = "") -> dict:
    """`answer` is [{text, refs}] after reference validation."""
    cur = conn.execute(
        "INSERT INTO chats (question, answer, removed_count, context_note, created_at) VALUES (?, ?, ?, ?, ?)",
        (question, json.dumps(answer), removed_count, context_note, clock.now()),
    )
    return _shape(one(conn.execute("SELECT * FROM chats WHERE id = ?", (cur.lastrowid,))))


def all(conn: sqlite3.Connection) -> list[dict]:
    """Newest first."""
    return [_shape(r) for r in rows(conn.execute("SELECT * FROM chats ORDER BY id DESC"))]
