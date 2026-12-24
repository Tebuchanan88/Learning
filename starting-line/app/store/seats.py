"""The people on the route: a real name against each seat, notes, what was asked."""
from __future__ import annotations

import json
import sqlite3

from .. import content
from ..db import one, rows

FIELDS = ("name", "notes", "asked", "request", "questions")  # questions: the PM's own, one to a line


def _shape(row: dict) -> dict:
    row["asked"] = json.loads(row["asked"] or "[]")
    return row


def all(conn: sqlite3.Connection) -> list[dict]:
    return [_shape(r) for r in rows(conn.execute("SELECT conv_id, name, notes, asked, request, questions FROM seats ORDER BY conv_id"))]


def get(conn: sqlite3.Connection, conv_id: str) -> dict | None:
    row = one(conn.execute("SELECT conv_id, name, notes, asked, request, questions FROM seats WHERE conv_id = ?", (conv_id,)))
    return _shape(row) if row else None


def put(conn: sqlite3.Connection, conv_id: str, **fields) -> dict:
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise ValueError(f"unknown seat fields: {sorted(unknown)}")
    conn.execute("INSERT OR IGNORE INTO seats (conv_id) VALUES (?)", (conv_id,))
    for key, value in fields.items():
        conn.execute(f"UPDATE seats SET {key} = ? WHERE conv_id = ?", (json.dumps(value) if key == "asked" else value, conv_id))
    return get(conn, conv_id)


def named(conn: sqlite3.Connection, name: str, route_id: str | None = None) -> list[dict]:
    """The seats a person sits in: [{conv_id, who}] where the name typed against the seat is this
    name (case and spacing aside). A person can sit in more than one. With `route_id`, only the
    seats of that route."""
    on_route = {c["id"] for c in (content.route(route_id) or {}).get("conversations", [])} if route_id else None
    wanted = " ".join((name or "").split()).lower()
    if not wanted:
        return []
    out = []
    for row in conn.execute("SELECT conv_id, name FROM seats WHERE trim(name) <> '' ORDER BY conv_id"):
        conv = content.conversation(row["conv_id"])
        if conv and (on_route is None or row["conv_id"] in on_route) and " ".join(row["name"].split()).lower() == wanted:
            out.append({"conv_id": row["conv_id"], "who": conv["who"]})
    return out
