"""The PM's answers to the route's questions, and how they changed."""
from __future__ import annotations

import sqlite3

from .. import clock, content
from ..db import one, rows
from . import events

FIELDS = ("text", "basis", "source", "waiting", "waiting_on", "skipped")
COLLAPSE_MINUTES = 10
ANSWER_CHANGED = "Closed when you changed your answer. It was judged against the earlier words."
_COLUMNS = "item_id, text, basis, source, waiting, waiting_on, skipped, updated_at, text_changed_at"


def _shape(row: dict) -> dict:
    row["waiting"], row["skipped"] = bool(row["waiting"]), bool(row["skipped"])
    return row


def all(conn: sqlite3.Connection) -> list[dict]:
    return [_shape(r) for r in rows(conn.execute(f"SELECT {_COLUMNS} FROM answers ORDER BY item_id"))]


def by_item(conn: sqlite3.Connection) -> dict[str, dict]:
    return {a["item_id"]: a for a in all(conn)}


def get(conn: sqlite3.Connection, item_id: str) -> dict | None:
    row = one(conn.execute(f"SELECT {_COLUMNS} FROM answers WHERE item_id = ?", (item_id,)))
    return _shape(row) if row else None


def state(answer: dict | None) -> str:
    """done | waiting | skipped | open, as the route shows it."""
    if answer and answer["text"].strip():
        return "done"
    if answer and answer["waiting"]:
        return "waiting"
    if answer and answer["skipped"]:
        return "skipped"
    return "open"


def basis_text(answer: dict) -> str:
    source = (answer.get("source") or "").strip()
    if answer["basis"] == "told":
        return "told" + (f" by {source}" if source else "")
    if answer["basis"] == "seen":
        return "seen myself" + (f": {source}" if source else "")
    return "my guess"


def put(conn: sqlite3.Connection, item_id: str, **fields) -> dict:
    """Set some fields of one answer. A change to the text, the basis or the
    source is written to the history; edits within ten minutes of each other
    are one entry, however long the run of them lasts (the page saves as the PM types, so a
    long sitting must not leave half-typed words behind as an earlier answer)."""
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise ValueError(f"unknown answer fields: {sorted(unknown)}")
    now = clock.now()
    before = get(conn, item_id)
    if before is None:
        conn.execute("INSERT INTO answers (item_id, updated_at) VALUES (?, ?)", (item_id, now))
        before = get(conn, item_id)
    after = {**before, **fields}
    conn.execute(
        "UPDATE answers SET text = ?, basis = ?, source = ?, waiting = ?, waiting_on = ?, skipped = ?, updated_at = ? WHERE item_id = ?",
        (after["text"], after["basis"], after["source"], int(after["waiting"]), after["waiting_on"], int(after["skipped"]), now, item_id),
    )
    said = lambda a: (a["text"], a["basis"], a["source"])  # noqa: E731
    if said(after) != said(before):
        if after["text"] != before["text"]:
            conn.execute("UPDATE answers SET text_changed_at = ? WHERE item_id = ?", (now, item_id))
            # Open disagreements with this answer were judged against the old words (store/conflicts.py).
            conn.execute("UPDATE conflicts SET status = 'settled', settled_note = ? WHERE b_answer_item_id = ? AND status = 'open'", (ANSWER_CHANGED, item_id))
        _record(conn, item_id, after, now)
    return get(conn, item_id)


def _record(conn: sqlite3.Connection, item_id: str, after: dict, now: str) -> None:
    last_two = rows(conn.execute("SELECT * FROM answer_history WHERE item_id = ? ORDER BY id DESC LIMIT 2", (item_id,)))
    last = last_two[0] if last_two else None
    values = (after["text"], after["basis"], after["source"])
    if last and (clock.parse(now) - clock.parse(last["changed_at"])).total_seconds() <= COLLAPSE_MINUTES * 60:
        earlier = last_two[1] if len(last_two) > 1 else None
        if earlier and (earlier["text"], earlier["basis"], earlier["source"]) == values:
            conn.execute("DELETE FROM answer_history WHERE id = ?", (last["id"],))  # changed and changed back
        else:
            conn.execute("UPDATE answer_history SET text = ?, basis = ?, source = ?, changed_at = ? WHERE id = ?", (*values, now, last["id"]))
        return
    if not last and not after["text"].strip():
        return  # nothing said yet: choosing a basis on an empty answer is not history
    conn.execute(
        "INSERT INTO answer_history (item_id, text, basis, source, opened_at, changed_at) VALUES (?, ?, ?, ?, ?, ?)",
        (item_id, *values, now, now),
    )
    verb = "changed" if last else "wrote"
    events.log(conn, "answer_changed", f"You {verb} your answer to: {content.question(item_id)}", f"#move/{item_id}")


def history(conn: sqlite3.Connection, item_id: str) -> list[dict]:
    """Every state the answer has had, newest first."""
    return rows(conn.execute("SELECT id, item_id, text, basis, source, changed_at FROM answer_history WHERE item_id = ? ORDER BY id DESC", (item_id,)))
