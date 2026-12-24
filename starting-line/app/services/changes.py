"""What is new since a moment in time. Computed here, never by the model."""
from __future__ import annotations

import sqlite3

from .. import content
from ..db import rows


def material_since(conn: sqlite3.Connection, since: str) -> dict:
    """New sources, new statements (not dismissed) and changed answers after `since`.

    Returns {"sources": [...], "statements": [...], "answers": [...], "any": bool}.
    Used for "what is new since the adopted version" and for the home screen.
    """
    sources = rows(conn.execute("SELECT id, title, kind, occurred_on, added_at, status FROM sources WHERE added_at > ? ORDER BY id", (since,)))
    statements = rows(conn.execute(
        """SELECT s.id, s.source_id, s.quote, s.kind, s.status, s.created_at, src.title AS source_title
           FROM statements s JOIN sources src ON src.id = s.source_id
           WHERE s.created_at > ? AND s.status <> 'dismissed' ORDER BY s.id""", (since,)))
    answers = rows(conn.execute("SELECT item_id, text, basis, text_changed_at FROM answers WHERE text_changed_at > ? ORDER BY item_id", (since,)))
    for a in answers:
        a["question"] = content.question(a["item_id"])
    return {"sources": sources, "statements": statements, "answers": answers, "any": bool(sources or statements or answers)}
