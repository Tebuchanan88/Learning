"""The brief: the PM's own answers and position, in the order their reader needs,
with what is not known yet said plainly."""
from __future__ import annotations

import sqlite3

from .. import clock, content
from ..store import answers, distillations, workspace

POSITION_SECTION = {"A": "a-position", "B": "b-bet"}


def build(conn: sqlite3.Connection) -> dict | None:
    """None when no starting line has been chosen yet."""
    ws = workspace.get(conn)
    route = content.route(ws["route"]) if ws else None
    if not route:
        return None
    saved = answers.by_item(conn)
    items = content.items(route["id"])
    sections = []
    for sec in route["brief"]["sections"]:
        feeders = [i for i in items if sec["id"] in i.get("feeds", [])]
        paras = []
        if sec["id"] == POSITION_SECTION.get(route["id"]) and ws["position"].strip():
            paras += _position(conn, ws["position"].strip())
        for item in feeders:
            answer = saved.get(item["id"])
            if answer and answer["text"].strip():
                paras.append({"item_id": item["id"], "text": answer["text"].strip(), "basis": answer["basis"], "basis_text": answers.basis_text(answer)})
        to_find_out = []
        for item in feeders:
            answer = saved.get(item["id"])
            state = answers.state(answer)
            if state in ("open", "waiting"):
                waiting_on = (answer["waiting_on"].strip() if answer else "") if state == "waiting" else ""
                to_find_out.append({"item_id": item["id"], "question": item["question"], "waiting": state == "waiting", "waiting_on": waiting_on})
        sections.append({
            "id": sec["id"], "heading": sec["heading"], "lead": sec["lead"], "paras": paras,
            "gap": None if paras else sec["emptyText"], "to_find_out": to_find_out,
        })
    return {
        "name": route["brief"]["name"], "route": route["id"], "audience": ws["audience"], "date": ws["date"],
        "product": ws["product"], "sections": sections,
    }


# After "rests on": each is a noun phrase, so the line reads as a sentence.
RESTS = {"guess": "my guess", "told": "what I was told", "seen": "what I saw myself", "document": "a document", "direction": "my adopted direction"}


def _position(conn: sqlite3.Connection, position: str) -> list[dict]:
    """Where the PM stands. If those words are the direction they adopted, unchanged, each line
    is given with what it rests on, worked out from what it cites; a guess stays marked as a
    guess. Otherwise it is one paragraph in their own words."""
    from ..ai import distill, shape  # the Claude layer imports the services, not the other way round

    adopted = distillations.latest_adopted(conn, "direction")
    if not adopted or distill.position_text(adopted).strip() != position:
        return [{"item_id": None, "text": position, "basis": "position", "basis_text": "my current view"}]
    paras = []
    for name in distill.SECTION_NAMES:
        for stored in adopted["content"].get("sections", {}).get(name, []):
            rests = shape.line(conn, stored)["rests_on"]
            basis_text = " and ".join(RESTS[r] for r in rests) if rests else "my own words"
            paras.append({"item_id": None, "text": f"{distill.SECTION_NAMES[name]}: {stored['text']}", "basis": "position",
                          "basis_text": "my current view; rests on " + basis_text if rests else "my current view, in my own words",
                          "rests_on": rests})
    return paras


def markdown(brief: dict) -> str:
    lines = [f"# {brief['name']}", ""]
    meta = [f"For {brief['audience']}" if brief["audience"] else "", clock.plain_date(brief["date"]) if brief["date"] else "", brief["product"]]
    meta = [m for m in meta if m]
    if meta:
        lines += [" · ".join(meta), ""]
    for sec in brief["sections"]:
        lines += [f"## {sec['heading']}", ""]
        for para in sec["paras"]:
            lines += [f"{para['text']} *({para['basis_text']})*", ""]
        if sec["gap"]:
            lines += [f"**Not known yet.** {sec['gap']}", ""]
        if sec["to_find_out"]:
            lines.append("Still to find out:" if sec["paras"] else "To find out:")
            for q in sec["to_find_out"]:
                waiting = f" (waiting on {q['waiting_on'] or 'someone'})" if q["waiting"] else ""
                lines.append(f"- {q['question']}{waiting}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"
