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
                            "source_added_at": s["source_added_at"], "speaker": s["speaker"], "speaker_confirmed": s["speaker_confirmed"],
                            "speaker_seats": s["speaker_seats"], "status": s["status"], "link": f"#library/{s['source_id']}"})
                continue
        elif parsed and parsed[0] == "direction":
            d = direction_sentence(conn, parsed[1])
            if d:
                own = d.pop("refs")
                out.append({"ref": ref, "type": "direction", **d, "repeats_commitment": repeats_commitment(conn, own),
                            "link": f"#direction/{d['distillation_id']}"})
                continue
        elif parsed:
            a = answers.get(conn, parsed[1])
            if a and a["text"].strip():
                out.append({"ref": ref, "type": "answer", "item_id": a["item_id"], "question": content.question(a["item_id"]),
                            "text": a["text"], "basis": a["basis"], "basis_text": answers.basis_text(a), "link": f"#move/{a['item_id']}"})
                continue
        out.append({"ref": ref, "type": "removed"})
    return out


OPINION_ONLY = "Rests on an opinion only."


def repeats_commitment(conn: sqlite3.Connection, refs: list[str]) -> bool:
    """True when a sentence of a direction rests only on commitments already made: everything it
    cites that still exists is a passage of kind commitment, and it cites at least one. Such a
    sentence repeats a promise; it is not a choice the direction made. A sentence that cites
    nothing (the PM's own line), an answer, or any other kind of passage is a choice."""
    kinds = []
    for ref in refs or []:
        parsed = parse_ref(ref)
        if parsed and parsed[0] == "statement":
            s = statements.get(conn, parsed[1])
            if s:
                kinds.append(s["kind"])
        elif parsed and parsed[0] == "answer":
            a = answers.get(conn, parsed[1])
            if a and a["text"].strip():
                kinds.append("answer")
    return bool(kinds) and all(k == "commitment" for k in kinds)


def line(conn: sqlite3.Connection, stored: dict) -> dict:
    """One {text, refs, ...} line with rests_on and the cited passages added, and a note when
    all it cites is opinion: a compliment or a stated intention shows what someone said, not
    what is so. The line is kept; the note is for the PM to weigh."""
    refs = stored.get("refs") or []
    rests = rests_on(conn, refs)
    if stored.get("quotes") and "document" not in rests:
        rests.append("document")
    found = cited(conn, refs)
    live = [c for c in found if c["type"] != "removed"]
    opinion_only = bool(live) and not stored.get("quotes") and all(c["type"] == "statement" and c["kind"] == "opinion" for c in live)
    return {**stored, "rests_on": rests, "cited": found, "opinion_only": opinion_only, "note": OPINION_ONLY if opinion_only else ""}


def review_note(conn: sqlite3.Connection, lines: list[dict], what: str) -> dict:
    """How many of the lines from documents that a draft or an answer cites the PM has not
    reviewed (neither kept nor dismissed), as one sentence. It is worked out from the record each
    time it is read, so it stays true as the PM reviews. A disclosure about this draft, shown
    with it; not a count of anything else. `lines` are shaped lines (with `cited`)."""
    seen: dict[int, str] = {}
    for l in lines:
        for c in l.get("cited") or []:
            if c["type"] == "statement":
                seen[c["statement_id"]] = c["status"]
    n, new = len(seen), sum(1 for status in seen.values() if status == "new")
    if not lines:
        sentence = ""
    elif not n:
        sentence = f"This {what} cites no line from your documents, so there is none for you to review."
    elif not new:
        sentence = f"You have reviewed every line from your documents that this {what} cites."
    elif n == 1:
        sentence = f"This {what} cites one line from your documents, and you have not reviewed it yet: you have neither kept nor dismissed it."
    else:
        sentence = (f"Of the {n} lines from your documents that this {what} cites, {'all' if new == n else new} "
                    f"{'is' if new == 1 else 'are'} not yet reviewed by you: you have neither kept nor dismissed {'it' if new == 1 else 'them'}.")
    return {"cited": n, "unreviewed": new, "sentence": sentence}
