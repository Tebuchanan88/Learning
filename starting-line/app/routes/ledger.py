"""What the PM puts on the ledger themselves.

    GET    /decisions?item_id=      the PM's own decisions, newest first
    POST   /decisions               file one: {text, decided_on?, look_again_on?, item_id?}
    PATCH  /decisions/{id}          {look_again_on ("" clears), outcome, outcome_note}
    DELETE /decisions/{id}
    GET    /beliefs                 route B: what must be true, from the answers to B4.1 and B4.3
    PUT    /beliefs                 {item_id, text, due_on ("" clears), outcome, outcome_note}
    POST   /beliefs/move            {item_id, from_text, to_text}: a reworded line takes its date with it

The lines taken from documents (commitments, decisions, requests, risks) are statements and
live in routes/sources.py.
"""
from __future__ import annotations

import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import clock, content
from ..deps import RowId, get_conn
from ..errors import invalid, not_found
from ..parsing import clean
from ..store import decisions, workspace

router = APIRouter()
Outcome = Literal["", "done", "not_done", "dropped"]
LOOK_AGAIN_EARLY = "The day to look again is before the day it was decided. Give a later day, or leave it empty."
DATE_FORM = "Give the date as year-month-day, for example 2026-03-14."


def _date(value: str | None) -> None:
    if value and not clock.is_iso_date(value):
        raise invalid(DATE_FORM)


class DecisionIn(BaseModel):
    text: str = Field(..., max_length=5000)
    decided_on: str = ""        # empty: today
    look_again_on: str = ""     # empty: no date to look again
    item_id: str = ""           # the move card it was filed from, if any


@router.get("/decisions")
def list_decisions(item_id: str | None = None, conn: sqlite3.Connection = Depends(get_conn)):
    return {"decisions": decisions.find(conn, item_id)}


@router.post("/decisions", status_code=201)
def add_decision(body: DecisionIn, conn: sqlite3.Connection = Depends(get_conn)):
    text = clean(body.text)
    if not text:
        raise invalid("Write what was decided first.")
    _date(body.decided_on)
    _date(body.look_again_on)
    if body.item_id and content.item(body.item_id) is None:
        raise not_found("That question")
    decided_on = body.decided_on or clock.today().isoformat()
    if body.look_again_on and body.look_again_on < decided_on:
        raise invalid(LOOK_AGAIN_EARLY)
    return decisions.add(conn, text, decided_on, body.look_again_on or None, body.item_id)


class DecisionPatch(BaseModel):
    look_again_on: str | None = None  # "" clears the date
    outcome: Outcome | None = None    # "" clears it
    outcome_note: str | None = Field(None, max_length=1000)


@router.patch("/decisions/{decision_id}")
def patch_decision(decision_id: RowId, body: DecisionPatch, conn: sqlite3.Connection = Depends(get_conn)):
    _date(body.look_again_on)
    before = decisions.get(conn, decision_id)
    if before and body.look_again_on and body.look_again_on < before["decided_on"]:
        raise invalid(LOOK_AGAIN_EARLY)
    updated = decisions.update(conn, decision_id, look_again_on=body.look_again_on or None, clear_look_again=body.look_again_on == "",
                               outcome=body.outcome, outcome_note=clean(body.outcome_note) if body.outcome_note is not None else None)
    if not updated:
        raise not_found("That decision")
    return updated


@router.delete("/decisions/{decision_id}")
def delete_decision(decision_id: RowId, conn: sqlite3.Connection = Depends(get_conn)):
    if not decisions.delete(conn, decision_id):
        raise not_found("That decision")
    return {"deleted": True}


def _route(conn: sqlite3.Connection) -> str | None:
    ws = workspace.get(conn)
    return ws["route"] if ws and ws["route"] else None


@router.get("/beliefs")
def list_beliefs(conn: sqlite3.Connection = Depends(get_conn)):
    return decisions.beliefs(conn, _route(conn))


class BeliefIn(BaseModel):
    item_id: str
    text: str = Field(..., max_length=50000)
    due_on: str | None = None       # "" clears the date
    outcome: Outcome | None = None
    outcome_note: str | None = Field(None, max_length=1000)


@router.put("/beliefs")
def put_belief(body: BeliefIn, conn: sqlite3.Connection = Depends(get_conn)):
    """A date or an outcome goes on a line that is in the PM's answer now, or that already has one."""
    _date(body.due_on)
    listed = decisions.beliefs(conn, _route(conn))
    item = next((i for i in listed["items"] if i["item_id"] == body.item_id), None)
    if item is None:
        raise not_found("That question")
    if body.text not in [e["text"] for e in item["entries"]]:
        raise invalid("That line is not in your answer as it stands. Open the ledger again to see the lines it has now.")
    decisions.set_belief(conn, body.item_id, body.text, due_on=body.due_on or None, clear_due=body.due_on == "",
                         outcome=body.outcome, outcome_note=clean(body.outcome_note) if body.outcome_note is not None else None)
    return decisions.beliefs(conn, _route(conn))


class BeliefMove(BaseModel):
    item_id: str
    from_text: str = Field(..., max_length=50000)
    to_text: str = Field(..., max_length=50000)


@router.post("/beliefs/move")
def move_belief(body: BeliefMove, conn: sqlite3.Connection = Depends(get_conn)):
    """The PM reworded a dated line: move its date and outcome from the old wording, which has
    left the answer, to a line that is in the answer now. Their press, never a guess of the app's."""
    listed = decisions.beliefs(conn, _route(conn))
    item = next((i for i in listed["items"] if i["item_id"] == body.item_id), None)
    if item is None:
        raise not_found("That question")
    entries = {e["text"]: e for e in item["entries"]}
    old, new = entries.get(body.from_text), entries.get(body.to_text)
    if old is None or old["in_answer"]:
        raise invalid("That line is still in your answer, or has no date kept. Open the ledger again to see how it stands.")
    if new is None or not new["in_answer"]:
        raise invalid("That line is not in your answer as it stands. Open the ledger again to see the lines it has now.")
    if not decisions.move_belief(conn, body.item_id, body.from_text, body.to_text):
        raise invalid("The line you chose already has a date or an outcome of its own. Clear it first, or choose another line.")
    return decisions.beliefs(conn, _route(conn))
