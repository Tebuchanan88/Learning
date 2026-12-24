"""The append-only log behind "since you were last here"."""
from __future__ import annotations

import sqlite3

from .. import clock
from ..db import rows

# Kinds in use. ref is a hash link the home screen can open.
KINDS = {
    "source_added", "source_read", "source_failed", "source_deleted", "answer_changed",
    "conflict_found", "conflict_settled", "direction_drafted", "direction_adopted",
    "roadmap_drafted", "roadmap_adopted", "workspace_started", "conflict_check_failed",
}


def log(conn: sqlite3.Connection, kind: str, summary: str, ref: str = "") -> int:
    """Write one event. `summary` is a full sentence the PM will read."""
    if kind not in KINDS:
        raise ValueError(f"unknown event kind: {kind}")
    cur = conn.execute("INSERT INTO events (at, kind, summary, ref) VALUES (?, ?, ?, ?)", (clock.now(), kind, summary, ref))
    return cur.lastrowid


# What the app did while the PM was not looking. Their own clicks are not news to them.
NEWS = ("source_read", "source_failed", "conflict_found", "conflict_check_failed")


def since(conn: sqlite3.Connection, after: str | None, limit: int = 30) -> tuple[list[dict], int]:
    """What the app found or finished after a timestamp, newest first. What the PM did themselves
    (added, wrote, drafted, adopted, settled) is left out. Returns (events, how many older ones were left out)."""
    if not after:
        return [], 0
    marks = ",".join("?" * len(NEWS))
    total = conn.execute(f"SELECT COUNT(*) FROM events WHERE at > ? AND kind IN ({marks})", (after, *NEWS)).fetchone()[0]
    found = rows(conn.execute(f"SELECT id, at, kind, summary, ref FROM events WHERE at > ? AND kind IN ({marks}) ORDER BY id DESC LIMIT ?", (after, *NEWS, limit)))
    return found, max(0, total - len(found))
