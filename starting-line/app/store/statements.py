"""Statements: exact quotes from sources, filed against the route's questions.
Also the person names found in sources (mentions)."""
from __future__ import annotations

import json
import re
import sqlite3

from .. import clock, content
from ..db import one, rows
from ..grounding import SourceText
from . import debriefs, seats

KINDS = ("fact", "decision", "commitment", "request", "opinion", "risk", "question")
STATUSES = ("new", "kept", "dismissed")
OUTCOMES = ("", "done", "not_done", "dropped")  # set by the PM on a dated line: it happened, it did not, it no longer applies
_SELECT = """SELECT s.id, s.source_id, s.quote, s.start, s."end", s.kind, s.speaker, s.when_text, s.due_on, s.outcome, s.outcome_note,
                    s.status, s.created_at, s.speaker_confirmed,
                    src.title AS source_title, src.kind AS source_kind, src.author AS source_author, src.occurred_on AS source_occurred_on,
                    src.added_at AS source_added_at, src.seat_id AS source_seat_id
             FROM statements s JOIN sources src ON src.id = s.source_id"""


def _with_items(conn: sqlite3.Connection, found: list[dict]) -> list[dict]:
    """Adds the questions each line is filed against, and the seats its speaker sits in."""
    if not found:
        return found
    ws = conn.execute("SELECT route FROM workspace WHERE id = 1").fetchone()
    route_id, seated = (ws["route"] if ws else "") or None, {}
    for s in found:
        s["speaker_confirmed"] = bool(s["speaker_confirmed"])
        if s["speaker"] not in seated:
            seated[s["speaker"]] = seats.named(conn, s["speaker"], route_id) if s["speaker"] else []
        s["speaker_seats"] = seated[s["speaker"]]
    marks = ",".join("?" * len(found))
    links: dict[int, list[str]] = {}
    for row in conn.execute(f"SELECT statement_id, item_id FROM statement_items WHERE statement_id IN ({marks}) ORDER BY item_id", [s["id"] for s in found]):
        links.setdefault(row["statement_id"], []).append(row["item_id"])
    for s in found:
        s["item_ids"] = links.get(s["id"], [])
    return found


def find(conn: sqlite3.Connection, *, item_id: str | None = None, kind: str | None = None, status: str | None = None,
         source_id: int | None = None, statuses: tuple[str, ...] | None = None, kinds: tuple[str, ...] | None = None) -> list[dict]:
    """Statements with their source's title and date and the items they are filed against.
    In source order, then by place in the text."""
    where, args = [], []
    if item_id:
        where.append("s.id IN (SELECT statement_id FROM statement_items WHERE item_id = ?)")
        args.append(item_id)
    for column, single, many in (("s.kind", kind, kinds), ("s.status", status, statuses)):
        values = (single,) if single else many
        if values:
            where.append(f"{column} IN ({','.join('?' * len(values))})")
            args.extend(values)
    if source_id is not None:
        where.append("s.source_id = ?")
        args.append(source_id)
    sql = _SELECT + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY s.source_id DESC, s.start"
    return _with_items(conn, rows(conn.execute(sql, args)))


def get(conn: sqlite3.Connection, statement_id: int) -> dict | None:
    row = one(conn.execute(_SELECT + " WHERE s.id = ?", (statement_id,)))
    return _with_items(conn, [row])[0] if row else None


def update(conn: sqlite3.Connection, statement_id: int, *, status: str | None = None, due_on: str | None = None,
           clear_due: bool = False, item_ids: list[str] | None = None, outcome: str | None = None,
           outcome_note: str | None = None, speaker_confirmed: bool | None = None, clear_speaker: bool = False) -> dict | None:
    """The PM's review of a statement: keep or dismiss, set a due date, say how it turned out,
    re-file it, and say whether the person named as its speaker did say it (confirm) or not
    (clear: the line stays, with no speaker)."""
    if get(conn, statement_id) is None:
        return None
    if status is not None:
        if status not in STATUSES:
            raise ValueError(f"unknown status: {status}")
        conn.execute("UPDATE statements SET status = ? WHERE id = ?", (status, statement_id))
    if clear_due:
        conn.execute("UPDATE statements SET due_on = NULL WHERE id = ?", (statement_id,))
    elif due_on is not None:
        conn.execute("UPDATE statements SET due_on = ? WHERE id = ?", (due_on, statement_id))
    if outcome is not None:
        if outcome not in OUTCOMES:
            raise ValueError(f"unknown outcome: {outcome}")
        conn.execute("UPDATE statements SET outcome = ? WHERE id = ?", (outcome, statement_id))
    if outcome_note is not None:
        conn.execute("UPDATE statements SET outcome_note = ? WHERE id = ?", (outcome_note, statement_id))
    if clear_speaker:
        conn.execute("UPDATE statements SET speaker = '', speaker_confirmed = 0 WHERE id = ?", (statement_id,))
    elif speaker_confirmed is not None:
        conn.execute("UPDATE statements SET speaker_confirmed = ? WHERE id = ? AND speaker <> ''", (int(speaker_confirmed), statement_id))
    if item_ids is not None:
        # From here on where this line is filed is the PM's doing: a later read does not add to it.
        conn.execute("DELETE FROM statement_items WHERE statement_id = ?", (statement_id,))
        conn.execute("UPDATE statements SET filed_by_pm = 1 WHERE id = ?", (statement_id,))
        _link(conn, statement_id, item_ids)
    return get(conn, statement_id)


def _link(conn: sqlite3.Connection, statement_id: int, item_ids) -> None:
    for item_id in dict.fromkeys(item_ids):
        conn.execute("INSERT OR IGNORE INTO statement_items (statement_id, item_id) VALUES (?, ?)", (statement_id, item_id))


def file(conn: sqlite3.Connection, source_id: int, candidates: list[dict], within: tuple[int, int] | None = None,
         route_id: str | None = None) -> dict:
    """File what the model proposed for one source, keeping only what the text supports.

    Each candidate is {quote, kind, speaker, when_text, item_ids}. A candidate
    is dropped if its quote is not an exact piece of the source text (after
    whitespace is normalised) or its kind is not known. The stored quote is
    the source's own characters, with offsets. A speaker is kept only when the name is
    written near the quote (SourceText.name_near: the same paragraph, or within
    grounding.SPEAKER_WINDOW characters); otherwise the line is filed with no speaker. A kept
    speaker is an attribution until the PM confirms it. A 'when' that is not written in the
    source is blanked. Item ids not on the route are taken
    off. In a debrief (a source with a seat) a quote that takes in one of the app's prompt lines,
    or the PM's own reading, is dropped and counted like a quote that is not in the text. A quote already filed for this source (same span, or inside one) is
    not filed twice. Its items are added to the existing statement only while the PM has
    not touched it: a statement they kept, dismissed or re-filed stays filed as they left it.

    `within` is the chunk's (start, end), used to find the right occurrence.
    Returns {"added": [ids], "dropped": n, "duplicates": n, "item_ids": [items that gained a statement]}.
    """
    row = conn.execute("SELECT text, seat_id FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not row:
        raise ValueError(f"no source {source_id}")
    text = SourceText(row["text"])
    # In a debrief the app's own prompt lines, and the PM's reading under "What surprised you?" in
    # one saved before that was kept out, are not what the person said: no line is taken from them.
    off_limits = debriefs.not_theirs(row["text"]) if row["seat_id"] else []
    valid_items = content.item_ids(route_id)
    gen = conn.execute("SELECT read_gen FROM sources WHERE id = ?", (source_id,)).fetchone()["read_gen"]
    existing = rows(conn.execute('SELECT id, start, "end", status, filed_by_pm FROM statements WHERE source_id = ?', (source_id,)))
    added, dropped, duplicates, touched = [], 0, 0, set()
    for cand in candidates or []:
        span = text.locate(cand.get("quote", ""), within) if isinstance(cand, dict) else None
        if span is None or cand.get("kind") not in KINDS or debriefs.touches(span, off_limits):
            dropped += 1
            continue
        items = [i for i in dict.fromkeys(cand.get("item_ids") or []) if i in valid_items]
        holder = next((e for e in existing if e["start"] <= span[0] and span[1] <= e["end"]), None)
        if holder:
            duplicates += 1
            conn.execute("UPDATE statements SET seen_gen = ? WHERE id = ?", (gen, holder["id"]))  # this read found it again
            if holder["status"] == "new" and not holder["filed_by_pm"]:
                before = {r["item_id"] for r in conn.execute("SELECT item_id FROM statement_items WHERE statement_id = ?", (holder["id"],))}
                _link(conn, holder["id"], items)
                touched.update(set(items) - before)
            continue
        speaker = (cand.get("speaker") or "").strip()
        when_text = (cand.get("when_text") or "").strip()
        cur = conn.execute(
            'INSERT INTO statements (source_id, quote, start, "end", kind, speaker, when_text, created_at, seen_gen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (source_id, text.text[span[0]:span[1]], span[0], span[1], cand["kind"],
             text.name_near(speaker, span) or "", when_text if text.has_phrase(when_text) else "", clock.now(), gen),
        )
        _link(conn, cur.lastrowid, items)
        existing.append({"id": cur.lastrowid, "start": span[0], "end": span[1], "status": "new", "filed_by_pm": 0})
        added.append(cur.lastrowid)
        touched.update(items)
    return {"added": added, "dropped": dropped, "duplicates": duplicates, "item_ids": sorted(touched)}


def cited_ids(conn: sqlite3.Connection) -> set[int]:
    """Statements that an answer to a question, a direction or a roadmap cites."""
    found: set[int] = set()

    def walk(value) -> None:
        if isinstance(value, dict):
            for key, inner in value.items():
                if key == "refs" and isinstance(inner, list):
                    found.update(int(r[1:]) for r in inner if isinstance(r, str) and re.fullmatch(r"s\d{1,12}", r))
                else:
                    walk(inner)
        elif isinstance(value, list):
            for inner in value:
                walk(inner)

    for table, column in (("chats", "answer"), ("distillations", "content")):
        for row in conn.execute(f"SELECT {column} FROM {table}"):
            try:
                walk(json.loads(row[0]))
            except ValueError:
                continue
    return found


def prune_unseen(conn: sqlite3.Connection, source_id: int) -> int:
    """After a whole source has been read again: remove the lines this read did not find again,
    but only those nothing rests on. A line the PM kept, dismissed, re-filed, dated or gave an
    outcome, a line in a disagreement and a line a draft or an answer cites all stay."""
    gen = conn.execute("SELECT read_gen FROM sources WHERE id = ?", (source_id,)).fetchone()["read_gen"]
    stale = [r["id"] for r in conn.execute(
        """SELECT id FROM statements s WHERE source_id = ? AND status = 'new' AND seen_gen < ? AND filed_by_pm = 0
             AND due_on IS NULL AND outcome = ''
             AND NOT EXISTS (SELECT 1 FROM conflicts c WHERE c.a_statement_id = s.id OR c.b_statement_id = s.id)""", (source_id, gen))]
    if not stale:
        return 0
    cited = cited_ids(conn)
    gone = [i for i in stale if i not in cited]
    conn.executemany("DELETE FROM statements WHERE id = ?", [(i,) for i in gone])
    return len(gone)


def unreviewed_items(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """Questions with lines the PM has not kept or dismissed yet: item id -> the titles of the sources they are from."""
    out: dict[str, list[str]] = {}
    for row in conn.execute(
            """SELECT si.item_id, src.title FROM statements s JOIN statement_items si ON si.statement_id = s.id
               JOIN sources src ON src.id = s.source_id WHERE s.status = 'new' ORDER BY s.id"""):
        titles = out.setdefault(row["item_id"], [])
        if row["title"] not in titles:
            titles.append(row["title"])
    return out


# ---- mentions ----

def file_mentions(conn: sqlite3.Connection, source_id: int, names: list[str]) -> dict:
    """Keep only names that are written in the source, as whole words.
    Returns {"added": [names], "dropped": n}."""
    row = conn.execute("SELECT text FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not row:
        raise ValueError(f"no source {source_id}")
    text = SourceText(row["text"])
    added, dropped = [], 0
    for name in dict.fromkeys(n for n in names or [] if isinstance(n, str)):
        written = text.has_name(name)
        if not written:
            dropped += 1
            continue
        cur = conn.execute("INSERT OR IGNORE INTO mentions (source_id, name) VALUES (?, ?)", (source_id, written))
        if cur.rowcount:
            added.append(written)
    return {"added": added, "dropped": dropped}


def mentions(conn: sqlite3.Connection, source_id: int | None = None) -> list[dict]:
    """Names found in sources, each with the sources it appears in."""
    sql = """SELECT m.name, m.source_id, src.title AS source_title, src.occurred_on AS source_occurred_on
             FROM mentions m JOIN sources src ON src.id = m.source_id"""
    args: list = []
    if source_id is not None:
        sql += " WHERE m.source_id = ?"
        args.append(source_id)
    grouped: dict[str, dict] = {}
    for row in conn.execute(sql + " ORDER BY m.name COLLATE NOCASE, m.source_id", args):
        entry = grouped.setdefault(row["name"], {"name": row["name"], "sources": []})
        entry["sources"].append({"id": row["source_id"], "title": row["source_title"], "occurred_on": row["source_occurred_on"]})
    return list(grouped.values())
