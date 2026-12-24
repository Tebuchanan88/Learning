"""The single workspace row: one PM, one product."""
from __future__ import annotations

import sqlite3

from .. import clock
from ..db import DATA_TABLES, one, rows
from . import events

FIELDS = ("route", "product", "audience", "date", "position", "day_one")
SITTING_GAP_MINUTES = 30


def get(conn: sqlite3.Connection) -> dict | None:
    return one(conn.execute("SELECT route, product, audience, date, position, day_one, created_at, last_seen_at, since_at FROM workspace WHERE id = 1"))


def update(conn: sqlite3.Connection, **fields) -> dict:
    """Create the workspace if there is none, then set the given fields."""
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise ValueError(f"unknown workspace fields: {sorted(unknown)}")
    if get(conn) is None:
        conn.execute("INSERT INTO workspace (id, created_at) VALUES (1, ?)", (clock.now(),))
        events.log(conn, "workspace_started", "You started this workspace.", "#today")
    for key, value in fields.items():
        conn.execute(f"UPDATE workspace SET {key} = ? WHERE id = 1", (value,))
    return get(conn)


def set_position(conn: sqlite3.Connection, text: str, replaced_by: str = "") -> None:
    """Where the PM stands, written by adopting a direction. What it said before is kept."""
    before = get(conn)
    old = (before["position"] if before else "").strip()
    if old and old != text.strip():
        conn.execute("INSERT INTO position_history (text, replaced_at, replaced_by) VALUES (?, ?, ?)", (before["position"], clock.now(), replaced_by))
    update(conn, position=text)


def position_history(conn: sqlite3.Connection) -> list[dict]:
    """Earlier wordings of where the PM stood, newest first."""
    return rows(conn.execute("SELECT id, text, replaced_at, replaced_by FROM position_history ORDER BY id DESC"))


def mark_seen(conn: sqlite3.Connection) -> dict | None:
    """Called when the PM opens the app, while it stays open and when they leave it, so that
    last_seen_at is the end of their last sitting. When they come back after a break,
    "since you were last here" starts from there."""
    ws = get(conn)
    if ws is None:
        return None
    now = clock.now()
    last = ws["last_seen_at"]
    if last is None:
        conn.execute("UPDATE workspace SET since_at = ?, last_seen_at = ? WHERE id = 1", (now, now))
    elif (clock.parse(now) - clock.parse(last)).total_seconds() > SITTING_GAP_MINUTES * 60:
        conn.execute("UPDATE workspace SET since_at = ?, last_seen_at = ? WHERE id = 1", (last, now))
    else:
        conn.execute("UPDATE workspace SET last_seen_at = ? WHERE id = 1", (now,))
    return get(conn)


def wipe(conn: sqlite3.Connection) -> None:
    """Delete everything the PM has entered or loaded. The schema stays, and so do the id
    counters: an id is never used twice, so nothing still running can file against a new row."""
    for table in DATA_TABLES:
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM search_index")
