"""Where two sources, or a source and the PM's answer, disagree on a question."""
from __future__ import annotations

import sqlite3

from .. import clock, content
from ..db import one, rows
from . import answers, events, statements


def add(conn: sqlite3.Connection, item_id: str, a_statement_id: int, *, b_statement_id: int | None = None,
        b_answer_item_id: str | None = None, answer_text: str | None = None) -> int | None:
    """Record one disagreement. Side a is a statement; side b is another
    statement or the PM's answer to an item. Returns the new id, or None if
    either side does not exist, the two sides are the same, or the pair is
    already recorded (in either order, open or settled).

    A disagreement with the PM's answer is a judgement about the words the answer had
    when it was judged, and those words are stored with it: `answer_text` is the answer as it
    was sent to the model. The PM may have changed the answer while the model was working; the
    card then shows the words that were judged and says the answer has changed since. Without
    `answer_text` the answer as it is now is taken. The same line can be recorded against the
    answer again once the answer has changed."""
    if (b_statement_id is None) == (b_answer_item_id is None):
        return None
    if not conn.execute("SELECT 1 FROM statements WHERE id = ?", (a_statement_id,)).fetchone():
        return None
    if b_statement_id is not None:
        if b_statement_id == a_statement_id or not conn.execute("SELECT 1 FROM statements WHERE id = ?", (b_statement_id,)).fetchone():
            return None
        low, high = sorted((a_statement_id, b_statement_id))
        if conn.execute("SELECT 1 FROM conflicts WHERE item_id = ? AND a_statement_id = ? AND b_statement_id = ?", (item_id, low, high)).fetchone():
            return None
        # the same two lines already settled on another question: the PM has dealt with this pair
        settled = one(conn.execute("SELECT settled_note FROM conflicts WHERE a_statement_id = ? AND b_statement_id = ? AND status = 'settled' LIMIT 1", (low, high)))
        cur = conn.execute("INSERT INTO conflicts (item_id, a_statement_id, b_statement_id, status, settled_note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                           (item_id, low, high, "settled" if settled else "open", settled["settled_note"] if settled else "", clock.now()))
        if settled:
            return cur.lastrowid
        sentence = f"Two sources disagree on: {content.question(item_id)}"
    else:
        if answer_text is None:
            answer = answers.get(conn, b_answer_item_id)
            answer_text = answer["text"] if answer else ""
        if not answer_text.strip():
            return None
        if conn.execute("SELECT 1 FROM conflicts WHERE item_id = ? AND a_statement_id = ? AND b_answer_item_id = ? AND answer_text = ?",
                        (item_id, a_statement_id, b_answer_item_id, answer_text)).fetchone():
            return None
        cur = conn.execute("INSERT INTO conflicts (item_id, a_statement_id, b_answer_item_id, answer_text, created_at) VALUES (?, ?, ?, ?, ?)",
                           (item_id, a_statement_id, b_answer_item_id, answer_text, clock.now()))
        sentence = f"A source disagrees with your answer to: {content.question(item_id)}"
    events.log(conn, "conflict_found", sentence, f"#move/{item_id}")
    return cur.lastrowid


def find(conn: sqlite3.Connection, *, status: str | None = None, item_id: str | None = None) -> list[dict]:
    """Conflicts with both sides filled in, ready to show side by side. An open conflict with a
    line the PM has dismissed is left out; it is back if they bring the line back."""
    where, args = [], []
    if status:
        where.append("status = ?")
        args.append(status)
    if item_id:
        where.append("item_id = ?")
        args.append(item_id)
    where.append("""NOT (status = 'open' AND EXISTS (SELECT 1 FROM statements s WHERE s.status = 'dismissed'
                        AND s.id IN (conflicts.a_statement_id, conflicts.b_statement_id)))""")
    sql = "SELECT * FROM conflicts WHERE " + " AND ".join(where) + " ORDER BY id DESC"
    return [_expand(conn, c) for c in rows(conn.execute(sql, args))]


def get(conn: sqlite3.Connection, conflict_id: int) -> dict | None:
    row = one(conn.execute("SELECT * FROM conflicts WHERE id = ?", (conflict_id,)))
    return _expand(conn, row) if row else None


def _expand(conn: sqlite3.Connection, c: dict) -> dict:
    c["question"] = content.question(c["item_id"])
    c["a"] = {"type": "statement", "statement": statements.get(conn, c["a_statement_id"])}
    if c["b_statement_id"] is not None:
        c["b"] = {"type": "statement", "statement": statements.get(conn, c["b_statement_id"])}
    else:
        # judged_text is what the answer said when the two were compared; it is what the card shows
        current = answers.get(conn, c["b_answer_item_id"])
        judged = c["answer_text"] if c["answer_text"] is not None else (current["text"] if current else "")
        c["b"] = {"type": "answer", "answer": current, "judged_text": judged, "changed_since": bool(current) and current["text"] != judged}
    return c


def settle(conn: sqlite3.Connection, conflict_id: int, *, status: str, settled_note: str | None = None) -> dict | None:
    """The PM settles a conflict, with a note on how, or opens it again."""
    before = get(conn, conflict_id)
    if not before:
        return None
    if status not in ("open", "settled"):
        raise ValueError(f"unknown status: {status}")
    note = before["settled_note"] if settled_note is None else settled_note
    conn.execute("UPDATE conflicts SET status = ?, settled_note = ? WHERE id = ?", (status, note, conflict_id))
    if before["b_statement_id"] is not None:  # the same two lines filed against other questions are the same disagreement
        conn.execute("UPDATE conflicts SET status = ?, settled_note = ? WHERE a_statement_id = ? AND b_statement_id = ?",
                     (status, note, before["a_statement_id"], before["b_statement_id"]))
    if status == "settled" and before["status"] != "settled":
        events.log(conn, "conflict_settled", f"You settled a disagreement on: {before['question']}", f"#move/{before['item_id']}")
    return get(conn, conflict_id)
