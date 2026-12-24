"""The people on the route: a real name against each seat, notes, what was asked."""
from __future__ import annotations

import json
import sqlite3

from ..db import one, rows

FIELDS = ("name", "notes", "asked", "request")


def _shape(row: dict) -> dict:
    row["asked"] = json.loads(row["asked"] or "[]")
    return row


def all(conn: sqlite3.Connection) -> list[dict]:
    return [_shape(r) for r in rows(conn.execute("SELECT conv_id, name, notes, asked, request FROM seats ORDER BY conv_id"))]


def get(conn: sqlite3.Connection, conv_id: str) -> dict | None:
    row = one(conn.execute("SELECT conv_id, name, notes, asked, request FROM seats WHERE conv_id = ?", (conv_id,)))
    return _shape(row) if row else None


def put(conn: sqlite3.Connection, conv_id: str, **fields) -> dict:
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise ValueError(f"unknown seat fields: {sorted(unknown)}")
    conn.execute("INSERT OR IGNORE INTO seats (conv_id) VALUES (?)", (conv_id,))
    for key, value in fields.items():
        conn.execute(f"UPDATE seats SET {key} = ? WHERE conv_id = ?", (json.dumps(value) if key == "asked" else value, conv_id))
    return get(conn, conv_id)
