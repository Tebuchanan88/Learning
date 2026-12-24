"""Turning stored lines into what the interface shows: what each line rests
on (worked out here from its references, never by the model) and the cited
passages themselves."""
from __future__ import annotations

import sqlite3

from .. import content
from ..grounding import direction_sentence, parse_ref, rests_on
from ..store import answers, statements


def cited(conn: sqlite3.Connection, refs: list[str]) -> list[dict]:
    """Each reference with what it points at now. A sentence of an adopted direction comes
    back as {"type": "direction", version, section, text, link}. A statement or answer that has
    since been removed comes back as {"ref", "type": "removed"}."""
    out = []
    for ref in refs or []:
        parsed = parse_ref(ref)
        if parsed and parsed[0] == "statement":
            s = statements.get(conn, parsed[1])
            if s:
                out.append({"ref": ref, "type": "statement", "statement_id": s["id"], "quote": s["quote"], "kind": s["kind"],
                            "source_id": s["source_id"], "source_title": s["source_title"], "source_occurred_on": s["source_occurred_on"],
                            "source_added_at": s["source_added_at"], "speaker": s["speaker"], "link": f"#library/{s['source_id']}"})
                continue
        elif parsed and parsed[0] == "direction":
            d = direction_sentence(conn, parsed[1])
            if d:
                out.append({"ref": ref, "type": "direction", **d, "link": f"#direction/{d['distillation_id']}"})
                continue
        elif parsed:
            a = answers.get(conn, parsed[1])
            if a and a["text"].strip():
                out.append({"ref": ref, "type": "answer", "item_id": a["item_id"], "question": content.question(a["item_id"]),
                            "text": a["text"], "basis": a["basis"], "basis_text": answers.basis_text(a), "link": f"#move/{a['item_id']}"})
                continue
        out.append({"ref": ref, "type": "removed"})
    return out


def line(conn: sqlite3.Connection, stored: dict) -> dict:
    """One {text, refs, ...} line with rests_on and the cited passages added."""
    refs = stored.get("refs") or []
    rests = rests_on(conn, refs)
    if stored.get("quotes") and "document" not in rests:
        rests.append("document")
    return {**stored, "rests_on": rests, "cited": cited(conn, refs)}
