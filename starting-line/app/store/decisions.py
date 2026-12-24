"""What the PM put on the ledger themselves: their own decisions, and the dates the tests of
their beliefs fall due.

A decision is the PM's own words, with the day it was taken and, if they want one, a day to
look at it again. A belief is a line of the PM's own answer to one of the route's "what must be
true" questions; the answer stays the record of what the belief says, and only the date its
test falls due and how it turned out are kept here, against the line's own words.
"""
from __future__ import annotations

import re
import sqlite3

from .. import clock, content
from ..db import one, rows
from . import answers

OUTCOMES = ("", "done", "not_done", "dropped")  # the same three the PM gives a dated commitment
# The questions whose answers hold what must be true and the line each test was given, per route.
BELIEF_ITEMS = {"B": ("B4.1", "B4.3")}
MIN_BELIEF_CHARS = 3
_BULLET = re.compile(r"^\s*(?:[-*\u2022\u2013]|\(?\d{1,2}[.)])\s+")
# After the last numbered belief on a line: a short label whose value is one of the list's own numbers
# ("Weakest: 1."). It is a verdict on the list, not a belief, so it and what follows it make no entry.
_VERDICT = re.compile(r"(?<=[.!?;])\s+[A-Z][A-Za-z' ]{1,40}:\s*\(?\d{1,2}\b")
_VERDICT_LINE = re.compile(r"\s*[A-Z][A-Za-z' ]{1,40}:\s*\(?\d{1,2}\b")
_NUMBERED_LINE = re.compile(r"\s*\d{1,2}[.)]\s+\S")
_SECOND_NUMBER = re.compile(r"(?<=\s)2[.)]\s+\S")
_COLUMNS = "id, text, decided_on, look_again_on, item_id, outcome, outcome_note, created_at"


# ---- the PM's own decisions ----

def _shape(row: dict | None) -> dict | None:
    if row:
        row["question"] = content.question(row["item_id"]) if row["item_id"] else ""
        row["link"] = f"#move/{row['item_id']}" if row["item_id"] else ""
    return row


def add(conn: sqlite3.Connection, text: str, decided_on: str, look_again_on: str | None = None, item_id: str = "") -> dict:
    cur = conn.execute("INSERT INTO decisions (text, decided_on, look_again_on, item_id, created_at) VALUES (?, ?, ?, ?, ?)",
                       (text, decided_on, look_again_on or None, item_id, clock.now()))
    return get(conn, cur.lastrowid)


def get(conn: sqlite3.Connection, decision_id: int) -> dict | None:
    return _shape(one(conn.execute(f"SELECT {_COLUMNS} FROM decisions WHERE id = ?", (decision_id,))))


def find(conn: sqlite3.Connection, item_id: str | None = None) -> list[dict]:
    """Newest decision first."""
    where, args = (" WHERE item_id = ?", (item_id,)) if item_id else ("", ())
    return [_shape(r) for r in rows(conn.execute(f"SELECT {_COLUMNS} FROM decisions{where} ORDER BY decided_on DESC, id DESC", args))]


def update(conn: sqlite3.Connection, decision_id: int, *, look_again_on: str | None = None, clear_look_again: bool = False,
           outcome: str | None = None, outcome_note: str | None = None) -> dict | None:
    """The words and the day of a decision are a record and do not change. The day to look
    again, and how it turned out, are the PM's to set."""
    if get(conn, decision_id) is None:
        return None
    if clear_look_again:
        conn.execute("UPDATE decisions SET look_again_on = NULL WHERE id = ?", (decision_id,))
    elif look_again_on is not None:
        conn.execute("UPDATE decisions SET look_again_on = ? WHERE id = ?", (look_again_on, decision_id))
    if outcome is not None:
        if outcome not in OUTCOMES:
            raise ValueError(f"unknown outcome: {outcome}")
        conn.execute("UPDATE decisions SET outcome = ? WHERE id = ?", (outcome, decision_id))
    if outcome_note is not None:
        conn.execute("UPDATE decisions SET outcome_note = ? WHERE id = ?", (outcome_note, decision_id))
    return get(conn, decision_id)


def delete(conn: sqlite3.Connection, decision_id: int) -> bool:
    return conn.execute("DELETE FROM decisions WHERE id = ?", (decision_id,)).rowcount > 0


def to_look_at(conn: sqlite3.Connection, on_or_before: str) -> list[dict]:
    """Decisions whose day to look again has come and that have no outcome yet, oldest first."""
    return [_shape(r) for r in rows(conn.execute(
        f"SELECT {_COLUMNS} FROM decisions WHERE look_again_on IS NOT NULL AND look_again_on <= ? AND outcome = '' ORDER BY look_again_on, id", (on_or_before,)))]


# ---- what must be true ----

def split_beliefs(text: str) -> list[str]:
    """The lines of an answer, each one belief or test line, in the PM's own words.

    Each line of the answer that is not empty is one entry. A line that numbers its parts in
    order from 1 ("1. ... 2. ... 3. ...") is cut at those numbers, and the last of them ends
    where a verdict on the list begins ("Weakest: 1. The sceptic picked 1 as well."): that tail
    is not a belief and makes no entry. A leading bullet or number is taken off; nothing else
    is changed. The same words twice count once.
    """
    out: list[str] = []
    numbered_before = False
    for line in (text or "").split("\n"):
        # A verdict on a line of its own ("Weakest: 1. ...") after beliefs written one per line.
        if numbered_before and _VERDICT_LINE.match(line) and not _SECOND_NUMBER.search(line):
            continue
        numbered_before = numbered_before or bool(_NUMBERED_LINE.match(line))
        pieces, want, at = [], 1, 0
        for match in re.finditer(r"(?:(?<=\s)|^)(\d{1,2})[.)]\s+(?=\S)", line):
            if int(match.group(1)) != want:
                continue
            lead = line[at:match.start()]
            if want > 1 or (lead.strip() and not lead.rstrip().endswith(":")):  # "Market:" before the list only introduces it
                pieces.append(lead)
            at, want = match.start(), want + 1
        pieces.append(line[at:])
        if want <= 2:   # not a numbered run: a lone "1." cuts nothing
            pieces = [line]
        else:
            verdict = _VERDICT.search(pieces[-1])
            if verdict:
                pieces[-1] = pieces[-1][:verdict.start()]
        for piece in pieces:
            piece = " ".join(_BULLET.sub("", piece).split())
            if len(piece) >= MIN_BELIEF_CHARS and piece not in out:
                out.append(piece)
    return out


def beliefs(conn: sqlite3.Connection, route_id: str | None) -> dict:
    """The "What must be true" section of the ledger: for each of the route's belief questions,
    the lines of the PM's answer with the date each is tested by. A dated line that is no longer
    in the answer is still listed (`in_answer` false), so a date is never dropped unseen.
    {"available": false, "items": []} on a route with no such questions."""
    item_ids = BELIEF_ITEMS.get(route_id or "", ())
    items = []
    for item_id in item_ids:
        if not content.item(item_id):
            continue
        answer = answers.get(conn, item_id)
        lines = split_beliefs(answer["text"]) if answer else []
        kept = {r["text"]: r for r in rows(conn.execute("SELECT id, item_id, text, due_on, outcome, outcome_note FROM belief_tests WHERE item_id = ? ORDER BY id", (item_id,)))}
        entries = [{"text": t, "due_on": (kept.get(t) or {}).get("due_on"), "outcome": (kept.get(t) or {}).get("outcome", ""),
                    "outcome_note": (kept.get(t) or {}).get("outcome_note", ""), "in_answer": True} for t in lines]
        entries += [{"text": t, "due_on": r["due_on"], "outcome": r["outcome"], "outcome_note": r["outcome_note"], "in_answer": False}
                    for t, r in kept.items() if t not in lines and (r["due_on"] or r["outcome"] or r["outcome_note"])]
        items.append({"item_id": item_id, "question": content.question(item_id), "link": f"#move/{item_id}",
                      "basis_text": answers.basis_text(answer) if answer and answer["text"].strip() else "", "entries": entries})
    return {"available": bool(item_ids), "items": items}


def set_belief(conn: sqlite3.Connection, item_id: str, text: str, *, due_on: str | None = None, clear_due: bool = False,
               outcome: str | None = None, outcome_note: str | None = None) -> dict:
    """Set the date a belief's test falls due, or how it turned out. `text` is the line as
    beliefs() gave it."""
    if outcome is not None and outcome not in OUTCOMES:
        raise ValueError(f"unknown outcome: {outcome}")
    conn.execute("INSERT OR IGNORE INTO belief_tests (item_id, text, updated_at) VALUES (?, ?, ?)", (item_id, text, clock.now()))
    if clear_due:
        conn.execute("UPDATE belief_tests SET due_on = NULL WHERE item_id = ? AND text = ?", (item_id, text))
    elif due_on is not None:
        conn.execute("UPDATE belief_tests SET due_on = ? WHERE item_id = ? AND text = ?", (due_on, item_id, text))
    if outcome is not None:
        conn.execute("UPDATE belief_tests SET outcome = ? WHERE item_id = ? AND text = ?", (outcome, item_id, text))
    if outcome_note is not None:
        conn.execute("UPDATE belief_tests SET outcome_note = ? WHERE item_id = ? AND text = ?", (outcome_note, item_id, text))
    conn.execute("UPDATE belief_tests SET updated_at = ? WHERE item_id = ? AND text = ?", (clock.now(), item_id, text))
    return one(conn.execute("SELECT item_id, text, due_on, outcome, outcome_note FROM belief_tests WHERE item_id = ? AND text = ?", (item_id, text)))


def move_belief(conn: sqlite3.Connection, item_id: str, from_text: str, to_text: str) -> bool:
    """Move the date and the outcome kept for a line that has left the answer onto a line that
    is in it now: the PM reworded the belief and says this is the same one. The caller has
    checked both lines. False when there is nothing kept for `from_text`, or `to_text` already
    has a date or an outcome of its own (nothing is written over)."""
    kept = one(conn.execute("SELECT id FROM belief_tests WHERE item_id = ? AND text = ?", (item_id, from_text)))
    target = one(conn.execute("SELECT id, due_on, outcome, outcome_note FROM belief_tests WHERE item_id = ? AND text = ?", (item_id, to_text)))
    if not kept or (target and (target["due_on"] or target["outcome"] or target["outcome_note"])):
        return False
    if target:
        conn.execute("DELETE FROM belief_tests WHERE id = ?", (target["id"],))
    conn.execute("UPDATE belief_tests SET text = ?, updated_at = ? WHERE id = ?", (to_text, clock.now(), kept["id"]))
    return True


def beliefs_due(conn: sqlite3.Connection, route_id: str | None, on_or_before: str) -> list[dict]:
    """Dated belief lines on this route with no outcome yet, due on or before a day, soonest first.
    `in_answer` is false for a line whose words have since left the PM's answer."""
    item_ids = BELIEF_ITEMS.get(route_id or "", ())
    if not item_ids:
        return []
    marks = ",".join("?" * len(item_ids))
    due = rows(conn.execute(
        f"""SELECT item_id, text, due_on FROM belief_tests WHERE item_id IN ({marks}) AND due_on IS NOT NULL AND due_on <= ? AND outcome = ''
            ORDER BY due_on, id""", (*item_ids, on_or_before)))
    lines: dict[str, list[str]] = {}
    for row in due:
        if row["item_id"] not in lines:
            answer = answers.get(conn, row["item_id"])
            lines[row["item_id"]] = split_beliefs(answer["text"]) if answer else []
        row["in_answer"] = row["text"] in lines[row["item_id"]]
    return due
