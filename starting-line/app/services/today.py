"""The home screen: one next move and what needs attention, in sentences.
Computed from the record. Claude is not involved, and nothing is counted or scored."""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from .. import clock, content
from ..db import rows
from ..store import answers, conflicts, decisions, distillations, events, sources, statements, workspace
from . import changes

DUE_SOON_DAYS = 7
MAX_UNANSWERED = 4  # sentences about unanswered questions with lines; the Route marks every one


def _short(text: str, limit: int = 110) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def _titles(names: list[str]) -> str:
    quoted = [f"\u201c{n}\u201d" for n in dict.fromkeys(names)]
    if len(quoted) <= 2:
        return " and ".join(quoted)
    return f"{quoted[0]}, {quoted[1]} and other sources"


def next_move(conn: sqlite3.Connection, route_id: str) -> dict | None:
    """The first question on the route that is not answered, waited on or set aside."""
    saved = answers.by_item(conn)
    for item in content.ordered_items(route_id):
        if answers.state(saved.get(item["id"])) == "open":
            titles = statements.unreviewed_items(conn).get(item["id"], [])
            return {"item_id": item["id"], "question": item["question"], "why": item["why"],
                    "stage": item["stage"]["name"], "when": item["stage"]["when"], "link": f"#move/{item['id']}",
                    "lines_from": titles,
                    "lines_sentence": f"Your documents already have lines on this, from {_titles(titles)}." if titles else ""}
    return None


def attention(conn: sqlite3.Connection, route_id: str) -> list[dict]:
    out: list[dict] = []

    for s in sources.all(conn):
        if s["status"] == "failed":
            reason = s["error"].rstrip(".") + "." if s["error"] else ""
            out.append({"kind": "source_failed", "link": f"#library/{s['id']}",
                        "sentence": f"\u201c{s['title']}\u201d could not be read in full. {reason} {sources.read_extent(s)} You can try again.".replace("  ", " ")})

    open_conflicts = conflicts.find(conn, status="open")
    seen_items: set[tuple] = set()
    for c in open_conflicts:
        # One sentence for a question, and one for a pair of lines however many questions it is filed against.
        key = (c["item_id"], c["b"]["type"])
        pair = (c["a_statement_id"], c["b_statement_id"]) if c["b_statement_id"] is not None else key
        if key in seen_items or pair in seen_items:
            continue
        seen_items.update({key, pair})
        if c["b"]["type"] == "answer":
            sentence = f"\u201c{c['a']['statement']['source_title']}\u201d disagrees with your answer to: {c['question']} Who could settle this?"
        else:
            names = _titles([c["a"]["statement"]["source_title"], c["b"]["statement"]["source_title"]])
            same = c["a"]["statement"]["source_id"] == c["b"]["statement"]["source_id"]
            sentence = (f"{names} says two different things on: {c['question']}" if same else f"{names} disagree on: {c['question']}") + " Who could settle this?"
        out.append({"kind": "conflict", "sentence": sentence, "link": f"#move/{c['item_id']}"})

    # New lines filed against a question the PM has already answered.
    route_items = content.item_ids(route_id)
    fresh = rows(conn.execute(
        """SELECT si.item_id, src.title FROM statements s
           JOIN statement_items si ON si.statement_id = s.id
           JOIN sources src ON src.id = s.source_id
           JOIN answers a ON a.item_id = si.item_id
           WHERE s.status = 'new' AND trim(a.text) <> '' AND s.created_at > COALESCE(a.text_changed_at, a.updated_at)
           ORDER BY s.id"""))
    by_item: dict[str, list[str]] = {}
    for row in fresh:
        if row["item_id"] in route_items:
            by_item.setdefault(row["item_id"], []).append(row["title"])
    for item in content.items(route_id):
        if item["id"] in by_item:
            out.append({"kind": "new_statements", "link": f"#move/{item['id']}",
                        "sentence": f"New lines from {_titles(by_item[item['id']])} may change your answer to: {item['question']}"})

    # Lines on questions the PM has not answered yet: what the documents already say before they start.
    saved, lined = answers.by_item(conn), statements.unreviewed_items(conn)
    unanswered = [(item, lined[item["id"]]) for item in content.ordered_items(route_id)
                  if item["id"] in lined and answers.state(saved.get(item["id"])) != "done"]
    for item, titles in unanswered[:MAX_UNANSWERED]:
        out.append({"kind": "unanswered_lines", "link": f"#move/{item['id']}",
                    "sentence": f"{_titles(titles)} {'has' if len(titles) == 1 else 'have'} lines on a question you have not answered: {item['question']}"})
    if len(unanswered) > MAX_UNANSWERED:
        out.append({"kind": "unanswered_lines_more", "link": "#route",
                    "sentence": "Your documents have lines on other questions you have not answered too. The route marks each one."})

    today = clock.today()
    soon = (today + timedelta(days=DUE_SOON_DAYS)).isoformat()

    def when_due(day: str, verb: str = "due") -> tuple[int, str]:
        days = (date.fromisoformat(day) - today).days
        return days, (f"is {verb} today" if days == 0 else f"is {verb} tomorrow" if days == 1 else f"is {verb} on {clock.plain_date(day)}" if days > 1
                      else f"was {verb} on {clock.plain_date(day)}")

    due = rows(conn.execute(
        """SELECT s.id, s.quote, s.due_on, s.kind, src.title FROM statements s JOIN sources src ON src.id = s.source_id
           WHERE s.kind IN ('commitment', 'request', 'decision') AND s.status <> 'dismissed' AND s.outcome = ''
             AND s.due_on IS NOT NULL AND s.due_on <= ?
           ORDER BY s.due_on, s.id""", (soon,)))
    for row in due:
        # A decision has no due date: the date on it is the day the PM set to look at it again.
        days, when = when_due(row["due_on"], "to be looked at again" if row["kind"] == "decision" else "due")
        after = " Say in the ledger how it turned out." if days < 0 else ""
        out.append({"kind": f"{row['kind']}_due", "link": "#ledger", "date": row["due_on"],
                    "sentence": f"A {row['kind']} {when}: \u201c{_short(row['quote'])}\u201d (from \u201c{row['title']}\u201d).{after}"})

    # The PM's own decisions: one sentence when the day they set to look again has come, until they say how it turned out.
    for d in decisions.to_look_at(conn, today.isoformat()):
        days = (date.fromisoformat(d["look_again_on"]) - today).days
        set_for = "today" if days == 0 else clock.plain_date(d["look_again_on"])
        out.append({"kind": "decision_look_again", "link": "#ledger", "date": d["look_again_on"],
                    "sentence": f"You decided on {clock.plain_date(d['decided_on'])}: \u201c{_short(d['text'])}\u201d You set {set_for} to look at it again. Say in the ledger how it turned out."})

    # What must be true: a line of the PM's own answer whose test falls due.
    for b in decisions.beliefs_due(conn, route_id, soon):
        days, when = when_due(b["due_on"])
        after = " Say in the ledger how it turned out." if days <= 0 else ""
        # The PM reworded or removed the line since: say so, and the ledger offers to move the date.
        gone = "" if b["in_answer"] else " This line is no longer in your answer. The ledger keeps its date and can move it to the line that replaced it."
        out.append({"kind": "belief_due", "link": "#ledger", "date": b["due_on"],
                    "sentence": f"The test of something you said must be true {when}: \u201c{_short(b['text'])}\u201d{after}{gone}"})

    for kind in distillations.KINDS:
        adopted = distillations.latest_adopted(conn, kind)
        if not adopted:
            continue
        newer = changes.material_since(conn, adopted["adopted_at"])
        if not newer["any"]:
            continue
        what = []
        if newer["sources"]:
            what.append(f"{_titles([s['title'] for s in newer['sources']])} {'was' if len(newer['sources']) == 1 else 'were'} added")
        elif newer["statements"]:
            what.append(f"new lines were filed from {_titles([s['source_title'] for s in newer['statements']])}")
        if newer["answers"]:
            what.append("you changed an answer" if len(newer["answers"]) == 1 else "you changed some answers")
        out.append({"kind": f"{kind}_behind", "link": f"#{kind}", "date": adopted["adopted_at"][:10],
                    "sentence": f"You adopted your {kind} on {clock.plain_date(adopted['adopted_at'])}, before {' and '.join(what)}. It may need another look."})

    for s in sources.all(conn):
        if s["status"] == "pending":
            out.append({"kind": "source_unread", "sentence": f"\u201c{s['title']}\u201d has been added but not read yet.", "link": f"#library/{s['id']}"})
    return sorted(out, key=lambda a: _rank(a, today.isoformat()))  # stable: within a rank the order above stands


# Kinds that carry a day the PM set or a document gave.
_DATED = {"commitment_due", "request_due", "decision_due", "decision_look_again", "belief_due"}


def _rank(entry: dict, today: str) -> int:
    """The order Today says things in: what has a day on it that has come or passed, then what
    stands in the way of reading and what disagrees, then days that are coming, then the rest
    (lines to look at, a version that has fallen behind, a source not read), which keep no day."""
    if entry["kind"] in _DATED:
        return 0 if entry["date"] <= today else 2
    if entry["kind"] in ("source_failed", "conflict"):
        return 1
    return 3


def build(conn: sqlite3.Connection) -> dict:
    ws = workspace.get(conn)
    if not ws or not ws["route"]:
        return {"setup_needed": True, "next_move": None, "attention": [], "since": [], "since_left_out": 0, "position": ""}
    since, left_out = events.since(conn, ws["since_at"])
    return {
        "setup_needed": False,
        "next_move": next_move(conn, ws["route"]),
        "attention": attention(conn, ws["route"]),
        "since": since,
        "since_left_out": left_out,
        "position": ws["position"],
    }
