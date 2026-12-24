"""Loaded material: the extracted text of each document, and its reading state."""
from __future__ import annotations

import sqlite3

from .. import clock
from ..db import one, rows
from ..grounding import split_chunks
from . import events, statements

KINDS = ("strategy", "meeting", "email", "other")
_LIST = "id, title, kind, author, occurred_on, added_at, filename, char_count, note, status, error, chunks_total, chunks_done, dropped_count, read_at, check_note, read_note, seat_id"


def add(conn: sqlite3.Connection, *, title: str, text: str, kind: str = "other", author: str = "",
        occurred_on: str = "", filename: str = "", note: str = "", seat_id: str = "") -> dict:
    """Store a source and cut it into chunks. It waits as 'pending' until it is read.
    `seat_id` is the seat a debrief is about (routes.json conversation id); '' for anything else."""
    if kind not in KINDS:
        raise ValueError(f"unknown source kind: {kind}")
    if not text.strip():
        raise ValueError("a source needs some text")
    cur = conn.execute(
        "INSERT INTO sources (title, kind, author, occurred_on, added_at, filename, text, char_count, note, seat_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (title, kind, author, occurred_on, clock.now(), filename, text, len(text), note, seat_id),
    )
    source_id = cur.lastrowid
    spans = split_chunks(text)
    for idx, (start, end) in enumerate(spans):
        conn.execute('INSERT INTO source_chunks (source_id, idx, start, "end", text) VALUES (?, ?, ?, ?, ?)', (source_id, idx, start, end, text[start:end]))
    conn.execute("UPDATE sources SET chunks_total = ? WHERE id = ?", (len(spans), source_id))
    events.log(conn, "source_added", f"You added \u201c{title}\u201d.", f"#library/{source_id}")
    return get(conn, source_id)


def all(conn: sqlite3.Connection) -> list[dict]:
    """Every source, newest first, without its text."""
    return rows(conn.execute(f"SELECT {_LIST} FROM sources ORDER BY id DESC"))


def get(conn: sqlite3.Connection, source_id: int, with_text: bool = False) -> dict | None:
    columns = _LIST + (", text" if with_text else "")
    return one(conn.execute(f"SELECT {columns} FROM sources WHERE id = ?", (source_id,)))


def chunks(conn: sqlite3.Connection, source_id: int, with_text: bool = True) -> list[dict]:
    columns = 'id, source_id, idx, start, "end", status, error, dropped_count' + (", text" if with_text else "")
    return rows(conn.execute(f"SELECT {columns} FROM source_chunks WHERE source_id = ? ORDER BY idx", (source_id,)))


def chunk(conn: sqlite3.Connection, chunk_id: int) -> dict | None:
    """One chunk with its text and its source's title, for showing an excerpt to the model."""
    return one(conn.execute(
        """SELECT c.id, c.source_id, c.idx, c.start, c."end", c.text, src.title AS source_title, src.kind AS source_kind,
                  src.occurred_on AS source_occurred_on, src.seat_id AS source_seat_id
           FROM source_chunks c JOIN sources src ON src.id = c.source_id WHERE c.id = ?""", (chunk_id,)))


def set_check_note(conn: sqlite3.Connection, source_id: int, note: str, failed: bool = True, log_event: bool = True) -> None:
    """What the check for disagreements did not cover after this source was read. '' when it covered
    everything. `failed` is False when the check ran but had to leave some passages out."""
    conn.execute("UPDATE sources SET check_note = ? WHERE id = ?", (note, source_id))
    source = get(conn, source_id)
    if note and source and log_event:
        events.log(conn, "conflict_check_failed", f"\u201c{source['title']}\u201d was read, but the check for disagreements {'did not finish' if failed else 'did not cover everything'}. {note}", f"#library/{source_id}")


def set_occurred_on(conn: sqlite3.Connection, source_id: int, occurred_on: str) -> dict | None:
    """The PM says when a source is from. '' clears it."""
    conn.execute("UPDATE sources SET occurred_on = ? WHERE id = ?", (occurred_on, source_id))
    return get(conn, source_id)


def delete(conn: sqlite3.Connection, source_id: int) -> bool:
    """Remove a source with its chunks, statements, mentions and any conflict that rests on them."""
    source = get(conn, source_id)
    if not source:
        return False
    conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
    events.log(conn, "source_deleted", f"You removed \u201c{source['title']}\u201d and everything filed from it.", "#library")
    return True


# ---- reading state: called by the Claude layer ----

def start_read(conn: sqlite3.Connection, source_id: int, fresh: bool) -> list[dict] | None:
    """Mark a source as being read and return the chunks still to read.

    fresh=True starts again: every chunk is read again. The lines already filed stay where they
    are, with their ids, dates and everything attached to them; a quote the new read finds again
    is matched to its line by its place in the text (statements.file), and when the whole source
    has been read the lines it did not find again, and that nothing rests on, are removed
    (statements.prune_unseen). The names found are collected again.
    fresh=False carries on: only chunks not yet read are returned.
    Returns None if the source is already being read or does not exist.
    """
    source = get(conn, source_id)
    if not source or source["status"] == "reading":
        return None
    if fresh:
        conn.execute("DELETE FROM mentions WHERE source_id = ?", (source_id,))
        conn.execute("UPDATE source_chunks SET status = 'pending', error = '', dropped_count = 0 WHERE source_id = ?", (source_id,))
        conn.execute("UPDATE sources SET chunks_done = 0, dropped_count = 0, check_note = '', read_note = '', read_gen = read_gen + 1 WHERE id = ?", (source_id,))
    else:
        conn.execute("UPDATE source_chunks SET status = 'pending', error = '' WHERE source_id = ? AND status = 'failed'", (source_id,))
    conn.execute("UPDATE sources SET status = 'reading', error = '' WHERE id = ?", (source_id,))
    return [c for c in chunks(conn, source_id) if c["status"] == "pending"]


def pending_count(conn: sqlite3.Connection, source_id: int, fresh: bool) -> int:
    """How many parts a read would send to Claude."""
    where = "" if fresh else " AND status <> 'read'"
    return conn.execute(f"SELECT COUNT(*) FROM source_chunks WHERE source_id = ?{where}", (source_id,)).fetchone()[0]


def chunk_failed(conn: sqlite3.Connection, chunk_id: int, error: str) -> None:
    """One part could not be read, and reading carries on with the rest."""
    conn.execute("UPDATE source_chunks SET status = 'failed', error = ? WHERE id = ? AND status <> 'read'", (error, chunk_id))


def add_read_note(conn: sqlite3.Connection, source_id: int, sentence: str) -> None:
    conn.execute("UPDATE sources SET read_note = trim(read_note || ' ' || ?) WHERE id = ? AND instr(read_note, ?) = 0", (sentence, source_id, sentence))


# ---- questions that wait for the check for disagreements ----

def need_check(conn: sqlite3.Connection, source_id: int, item_ids) -> None:
    conn.executemany("INSERT OR IGNORE INTO source_checks (source_id, item_id) VALUES (?, ?)", [(source_id, i) for i in item_ids])


def checks_waiting(conn: sqlite3.Connection, source_id: int) -> list[str]:
    return [r["item_id"] for r in conn.execute("SELECT item_id FROM source_checks WHERE source_id = ? ORDER BY item_id", (source_id,))]


def check_done(conn: sqlite3.Connection, source_id: int, item_id: str) -> None:
    conn.execute("DELETE FROM source_checks WHERE source_id = ? AND item_id = ?", (source_id, item_id))


def chunk_done(conn: sqlite3.Connection, chunk_id: int, dropped: int = 0) -> None:
    """One chunk has been read and its statements filed. `dropped` is how many
    quotes or names from it did not match the text and were thrown away."""
    chunk = one(conn.execute("SELECT source_id, status FROM source_chunks WHERE id = ?", (chunk_id,)))
    if not chunk or chunk["status"] == "read":
        return
    conn.execute("UPDATE source_chunks SET status = 'read', error = '', dropped_count = ? WHERE id = ?", (dropped, chunk_id))
    _recount(conn, chunk["source_id"])


def finish_read(conn: sqlite3.Connection, source_id: int) -> dict | None:
    """Mark the source read, if every chunk has been. Otherwise it is failed, and says so."""
    _recount(conn, source_id)
    source = get(conn, source_id)
    if not source:
        return None
    if source["chunks_done"] < source["chunks_total"]:
        bad = [c for c in chunks(conn, source_id, with_text=False) if c["status"] != "read"]
        named = ", ".join(str(c["idx"] + 1) for c in bad[:12]) + (" and others" if len(bad) > 12 else "")
        reason = next((c["error"] for c in bad if c["error"]), "")
        return fail_read(conn, source_id, f"Part {named} of {source['chunks_total']} could not be read. {reason} The other parts were read and filed.".replace("  ", " "))
    statements.prune_unseen(conn, source_id)
    conn.execute("UPDATE sources SET status = 'read', error = '', read_at = ? WHERE id = ?", (clock.now(), source_id))
    events.log(conn, "source_read", f"\u201c{source['title']}\u201d has been read.", f"#library/{source_id}")
    return get(conn, source_id)


def fail_read(conn: sqlite3.Connection, source_id: int, error: str, chunk_id: int | None = None) -> dict | None:
    """Mark the source failed. What was read before the failure stays filed and is counted."""
    if chunk_id is not None:
        conn.execute("UPDATE source_chunks SET status = 'failed', error = ? WHERE id = ? AND status <> 'read'", (error, chunk_id))
    _recount(conn, source_id)
    source = get(conn, source_id)
    if not source:
        return None
    conn.execute("UPDATE sources SET status = 'failed', error = ? WHERE id = ?", (error, source_id))
    events.log(conn, "source_failed", f"\u201c{source['title']}\u201d could not be read in full. {read_extent(source)}", f"#library/{source_id}")
    return get(conn, source_id)


def recover_interrupted(conn: sqlite3.Connection) -> int:
    """At startup nothing can be mid-read. Any source left 'reading' was cut off; its check_note
    names the questions that gained lines from it and still wait for the check for disagreements."""
    stuck = rows(conn.execute("SELECT id FROM sources WHERE status = 'reading'"))
    for row in stuck:
        fail_read(conn, row["id"], "Reading stopped when the app restarted.")
        note_unchecked(conn, row["id"])
    return len(stuck)


def note_unchecked(conn: sqlite3.Connection, source_id: int) -> None:
    """Reading stopped early: say which questions gained lines that nothing has compared yet."""
    waiting = checks_waiting(conn, source_id)
    if waiting and get(conn, source_id):
        set_check_note(conn, source_id, "These questions gained lines that have not been checked for disagreements, because the reading did not finish: "
                       f"{', '.join(waiting)}. They are checked when it does, or use \u201cCheck for disagreements again\u201d on the move.", log_event=False)


def read_extent(source: dict) -> str:
    """How much of a source was read, as a sentence."""
    done, total = source["chunks_done"], source["chunks_total"]
    if total and done >= total:
        return "All of it was read."
    if done == 0:
        return "None of it was read."
    return f"{done} of {total} parts were read; the rest was not."


def _recount(conn: sqlite3.Connection, source_id: int) -> None:
    conn.execute(
        """UPDATE sources SET
             chunks_done = (SELECT COUNT(*) FROM source_chunks WHERE source_id = ?1 AND status = 'read'),
             dropped_count = (SELECT COALESCE(SUM(dropped_count), 0) FROM source_chunks WHERE source_id = ?1)
           WHERE id = ?1""",
        (source_id,),
    )
