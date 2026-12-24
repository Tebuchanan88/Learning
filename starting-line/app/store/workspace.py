"""The single workspace row: one PM, one product."""
from __future__ import annotations

import sqlite3

from .. import clock
from ..db import DATA_TABLES, one, rows
from . import events

FIELDS = ("route", "product", "audience", "date", "position", "day_one")
SITTING_GAP_MINUTES = 30
COLLAPSE_MINUTES = 10  # as for answers: the edits of one sitting are one entry in a history


def get(conn: sqlite3.Connection) -> dict | None:
    return one(conn.execute("SELECT route, product, audience, date, position, day_one, created_at, last_seen_at, since_at FROM workspace WHERE id = 1"))


def update(conn: sqlite3.Connection, **fields) -> dict:
    """Create the workspace if there is none, then set the given fields. What "where you stand"
    and the day-one picture said before a change is kept (position_history, day_one_history)."""
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise ValueError(f"unknown workspace fields: {sorted(unknown)}")
    before = get(conn)
    if before is None:
        conn.execute("INSERT INTO workspace (id, created_at) VALUES (1, ?)", (clock.now(),))
        events.log(conn, "workspace_started", "You started this workspace.", "#today")
        before = get(conn)
    if "position" in fields:
        _keep(conn, "position_history", before["position"], fields["position"])
    if "day_one" in fields:
        _keep(conn, "day_one_history", before["day_one"], fields["day_one"])
    _set(conn, **fields)
    return get(conn)


def _set(conn: sqlite3.Connection, **fields) -> None:
    for key, value in fields.items():
        conn.execute(f"UPDATE workspace SET {key} = ? WHERE id = 1", (value,))


def _keep(conn: sqlite3.Connection, table: str, old: str, new: str) -> None:
    """The PM retyped a text: keep what it said before. The page saves as they type, so the
    changes of one sitting are one entry: the words from before the sitting. A sitting lasts
    while each save comes within COLLAPSE_MINUTES of the save before it (`typed_at`), however
    long the whole of it takes, so half-typed words are never kept as an earlier wording.
    Typing back to the words from before removes the entry again."""
    if not old.strip() or old.strip() == new.strip():
        return
    now = clock.now()
    last = one(conn.execute(f"SELECT * FROM {table} ORDER BY id DESC LIMIT 1"))
    typed = last is not None and not last.get("replaced_by")  # an entry written by adopting a direction is closed
    if typed and (clock.parse(now) - clock.parse(last["typed_at"] or last["replaced_at"])).total_seconds() <= COLLAPSE_MINUTES * 60:
        if last["text"].strip() == new.strip():
            conn.execute(f"DELETE FROM {table} WHERE id = ?", (last["id"],))  # changed and changed back
        else:
            conn.execute(f"UPDATE {table} SET typed_at = ? WHERE id = ?", (now, last["id"]))  # the sitting goes on
        return
    conn.execute(f"INSERT INTO {table} (text, replaced_at, typed_at) VALUES (?, ?, ?)", (old, now, now))


def set_position(conn: sqlite3.Connection, text: str, replaced_by: str = "") -> None:
    """Where the PM stands, written by adopting a direction. What it said before is kept."""
    before = get(conn)
    old = (before["position"] if before else "").strip()
    if old and old != text.strip():
        conn.execute("INSERT INTO position_history (text, replaced_at, replaced_by) VALUES (?, ?, ?)", (before["position"], clock.now(), replaced_by))
    if before is None:
        update(conn)
    _set(conn, position=text)


def position_history(conn: sqlite3.Connection) -> list[dict]:
    """Earlier wordings of where the PM stood, newest first. `replaced_by` names the direction
    that replaced it, or is empty when the PM retyped it."""
    return rows(conn.execute("SELECT id, text, replaced_at, replaced_by FROM position_history ORDER BY id DESC"))


def day_one_history(conn: sqlite3.Connection) -> list[dict]:
    """Earlier wordings of what the PM was told at the start, newest first."""
    return rows(conn.execute("SELECT id, text, replaced_at FROM day_one_history ORDER BY id DESC"))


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
