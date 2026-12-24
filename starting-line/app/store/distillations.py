"""Direction and roadmap drafts, and the versions the PM adopted."""
from __future__ import annotations

import json
import sqlite3

from .. import clock
from ..db import one, rows
from . import events

KINDS = ("direction", "roadmap")
_COLUMNS = "id, kind, version, created_at, model, content, removed_count, context_note, status, adopted_at"


def _shape(row: dict | None) -> dict | None:
    if row:
        row["content"] = json.loads(row["content"])
    return row


def create(conn: sqlite3.Connection, kind: str, content: dict, *, model: str = "", removed_count: int = 0, context_note: str = "") -> dict:
    """Save a new draft as the next version of its kind."""
    if kind not in KINDS:
        raise ValueError(f"unknown distillation kind: {kind}")
    version = conn.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM distillations WHERE kind = ?", (kind,)).fetchone()[0]
    cur = conn.execute(
        "INSERT INTO distillations (kind, version, created_at, model, content, removed_count, context_note) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (kind, version, clock.now(), model, json.dumps(content), removed_count, context_note),
    )
    events.log(conn, f"{kind}_drafted", f"A {kind} draft was written from your material.", f"#{kind}")
    return get(conn, cur.lastrowid)


def get(conn: sqlite3.Connection, distillation_id: int) -> dict | None:
    return _shape(one(conn.execute(f"SELECT {_COLUMNS} FROM distillations WHERE id = ?", (distillation_id,))))


def find(conn: sqlite3.Connection, kind: str | None = None) -> list[dict]:
    """Newest version first."""
    if kind:
        found = rows(conn.execute(f"SELECT {_COLUMNS} FROM distillations WHERE kind = ? ORDER BY version DESC", (kind,)))
    else:
        found = rows(conn.execute(f"SELECT {_COLUMNS} FROM distillations ORDER BY kind, version DESC"))
    return [_shape(r) for r in found]


def latest_adopted(conn: sqlite3.Connection, kind: str) -> dict | None:
    return _shape(one(conn.execute(f"SELECT {_COLUMNS} FROM distillations WHERE kind = ? AND status = 'adopted' ORDER BY adopted_at DESC, id DESC LIMIT 1", (kind,))))


def update_content(conn: sqlite3.Connection, distillation_id: int, content: dict) -> dict | None:
    """The PM's edits to a draft. An adopted version is a record and does not change."""
    current = get(conn, distillation_id)
    if not current:
        return None
    if current["status"] == "adopted":
        raise ValueError("an adopted version cannot be edited")
    conn.execute("UPDATE distillations SET content = ? WHERE id = ?", (json.dumps(content), distillation_id))
    return get(conn, distillation_id)


def keep_record(conn: sqlite3.Connection, distillation_id: int, content: dict) -> None:
    """Write the stored content of a version whatever its status. Only for adding to the record
    something an adopted version should have carried from the start (ai/distill._store_groups);
    never for changing its words."""
    conn.execute("UPDATE distillations SET content = ? WHERE id = ?", (json.dumps(content), distillation_id))


def adopt(conn: sqlite3.Connection, distillation_id: int) -> dict | None:
    """Mark a draft as adopted. For a direction the caller also writes workspace.position."""
    current = get(conn, distillation_id)
    if not current:
        return None
    if current["status"] != "adopted":
        conn.execute("UPDATE distillations SET status = 'adopted', adopted_at = ? WHERE id = ?", (clock.now(), distillation_id))
        events.log(conn, f"{current['kind']}_adopted", f"You adopted your {current['kind']}.", f"#{current['kind']}")
    return get(conn, distillation_id)
