"""Routes that call Claude: reading a source, and the small jobs.

    POST /sources/{source_id}/read      read a source in the background (job 1, then job 2)
    POST /ai/find-conflicts/{item_id}   check one question's passages for disagreements again (job 2)
    POST /ai/question-answer/{item_id}  up to three questions about the PM's answer (job 3)
    POST /ai/draft-request/{conv_id}    a three-sentence ask for someone's time (job 4)
    POST /ai/ask                        answer a question over the material, with citations (job 5)
    POST /ai/check-questions/{conv_id}  check the PM's own questions for one person (job 8)
    POST /seats/{conv_id}/debrief       save a debrief as a source for that seat and date, and read it (job 1)
    GET  /chats                         earlier questions and answers
    GET  /ai/status                     can Claude features run here, and if not, why

These routes do not use the per-request connection: a Claude call takes a long
time and a request-long write transaction would block every other write. Each
job opens short sessions of its own.
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .. import clock, content, db
from ..ai import jobs, llm as llm_mod, reading
from ..config import LONG_SOURCE_PARTS, MAX_TEXT_CHARS, Config
from ..deps import RowId, get_conn, get_config
from ..errors import ApiError, invalid, not_found
from ..parsing import clean, one_line
from ..store import chats, debriefs, seats, settings, sources, workspace

router = APIRouter()
MAX_SEAT_NOTES = 200_000  # the same limit PUT /seats puts on notes


def _model(config: Config) -> str:
    with db.session(config.db_path, write=False) as conn:
        return settings.model(conn, config)[0]


class ReadIn(BaseModel):
    fresh: bool | None = None  # true: read it all again. Default: again if it was read, carry on if it failed
    confirm_long: bool = False  # the PM has said yes to a read of many parts


@router.post("/sources/{source_id}/read", status_code=202)
def read_source(source_id: RowId, request: Request, body: ReadIn | None = None, config: Config = Depends(get_config)):
    """Start reading. Answers at once with the source (status 'reading'); poll GET /sources/{id}."""
    llm = llm_mod.llm_for(request)  # no credentials: say so before anything changes
    return _start_read(config, llm, source_id, body)


def _start_read(config: Config, llm, source_id: int, body: ReadIn | None = None) -> dict:
    model = _model(config)
    reading.reap(config)
    if not reading.reserve(config, source_id):
        raise ApiError(409, "reading", "This source is already being read.")
    try:
        with db.session(config.db_path) as conn:
            source = sources.get(conn, source_id)
            if not source:
                raise not_found("That source")
            if source["status"] == "reading":
                raise ApiError(409, "reading", "This source is already being read.")
            fresh = body.fresh if body and body.fresh is not None else source["status"] == "read"
            parts = sources.pending_count(conn, source_id, fresh)
            if parts > LONG_SOURCE_PARTS and not (body and body.confirm_long):
                raise ApiError(409, "confirm_long", f"This would send {parts} parts to Claude, one request each. Say yes to read all of them. You can stop the reading at any point.")
            ws = workspace.get(conn)
            route_id = ws["route"] if ws and ws["route"] else None
            chunks = sources.start_read(conn, source_id, fresh)
            if not chunks:
                reading.release(config, source_id)
                return sources.finish_read(conn, source_id)  # nothing was left to read
            source = sources.get(conn, source_id)
    except BaseException:
        reading.release(config, source_id)
        raise
    reading.start(config, llm, model, source_id, chunks, route_id)  # after the commit, so the thread sees 'reading'
    return source


# ---- a debrief after a conversation ----

# The three prompts of the Debrief screen in routes.json (form.screens), in its order. A test keeps them in step.
DEBRIEF_PROMPTS = debriefs.PROMPTS
KEPT_AS_NOTE = "What surprised you is your reading, not their words, so it was not sent to be read or put in the library. It is in your notes for this seat."


class DebriefIn(BaseModel):
    said: str = Field("", max_length=200000)
    surprised: str = Field("", max_length=200000)
    asked_for: str = Field("", max_length=200000)
    occurred_on: str = ""  # the day of the conversation; empty: today


@router.post("/seats/{conv_id}/debrief", status_code=201)
def debrief(conv_id: str, body: DebriefIn, request: Request, config: Config = Depends(get_config)):
    """Store the PM's notes on one conversation.

    What they said and what they asked for become a source of its own, for the seat and the day,
    and the ordinary reading of it is started, so its lines are filed like any other source's.
    The PM wrote it, so it has no author: the seat says who the conversation was with. What
    surprised the PM is their own reading and is kept out of the evidence: it is added to their
    notes for the seat, under the day, and is never read, marked or cited as the person's words.

    The notes are saved first and whatever happens next: with no Claude credentials, or if
    reading cannot start, the answer says so and the debrief waits in the library.
    Answers {source (null when only the PM's reading was written), reading, message, seat, kept_as_note}."""
    conv = content.conversation(conv_id)
    if conv is None:
        raise not_found("That seat")
    if body.occurred_on and not clock.is_iso_date(body.occurred_on):
        raise invalid("Give the date as year-month-day, for example 2026-03-14.")
    parts = {key: clean(getattr(body, key)) for key, _ in DEBRIEF_PROMPTS}
    if not any(parts.values()):
        raise invalid("There is nothing to save yet. Write your notes under at least one of the three prompts.")
    text, reading_of = debriefs.source_text(parts), parts[debriefs.OWN_READING]
    if len(text) > MAX_TEXT_CHARS:
        raise ApiError(413, "too_large", f"That is over {MAX_TEXT_CHARS:,} characters, which is more than is read as one source. Save it in parts.")
    day = body.occurred_on or clock.today().isoformat()
    source = None
    with db.session(config.db_path) as conn:
        seat = seats.get(conn, conv_id) or {}
        if reading_of:
            noted = f"What surprised me, {clock.plain_date(day)}: {reading_of}"
            notes = ((seat.get("notes") or "").rstrip() + "\n\n" + noted).strip()
            if len(notes) > MAX_SEAT_NOTES:
                raise ApiError(413, "too_large", "Your notes for this seat are too long to add what surprised you to them. Shorten the notes or what you wrote, then save again.")
            seat = seats.put(conn, conv_id, notes=notes)
        if text:
            name = one_line(seat.get("name") or "")
            who = f"{name} ({conv['who']})" if name else conv["who"]
            # The day is not in the title: it is stored as the source's date and shown beside the title everywhere.
            source = sources.add(conn, title=f"Debrief: {who}", text=text, kind="meeting", author="", occurred_on=day, seat_id=conv_id)
    out = {"source": source, "reading": False, "message": "", "seat": seat or None, "kept_as_note": bool(reading_of)}
    if source is None:
        return {**out, "message": KEPT_AS_NOTE + " Nothing was saved to the library, because nothing was written under the other two prompts."}
    try:
        llm = llm_mod.llm_for(request)
        return {**out, "source": _start_read(config, llm, source["id"]), "reading": True, "message": KEPT_AS_NOTE if reading_of else ""}
    except ApiError as exc:
        # The notes are kept. Say plainly that they were not read, and why.
        return {**out, "message": f"Your debrief is saved in the library, but it has not been read: {exc.message} You can read it from the library later."
                                  + (" " + KEPT_AS_NOTE if reading_of else "")}


@router.post("/sources/{source_id}/stop")
def stop_reading(source_id: RowId, config: Config = Depends(get_config)):
    """Ask a read in progress to stop. It stops before the next part is sent; what was read stays filed."""
    reading.reap(config)
    with db.session(config.db_path, write=False) as conn:
        source = sources.get(conn, source_id)
    if not source:
        raise not_found("That source")
    if source["status"] != "reading" or not reading.stop(config, source_id):
        raise ApiError(409, "not_reading", "This source is not being read.")
    return {**source, "stopping": True}


@router.get("/ai/status")
def ai_status(request: Request, config: Config = Depends(get_config)):
    if getattr(request.app.state, "llm", None) is not None:
        return {"available": True, "kind": "scripted", "message": ""}
    return llm_mod.status(config)


@router.post("/ai/find-conflicts/{item_id}")
def find_conflicts(item_id: str, request: Request, config: Config = Depends(get_config)):
    return jobs.find_conflicts(config, llm_mod.llm_for(request), _model(config), item_id)


@router.post("/ai/question-answer/{item_id}")
def question_answer(item_id: str, request: Request, config: Config = Depends(get_config)):
    return jobs.question_answer(config, llm_mod.llm_for(request), _model(config), item_id)


@router.post("/ai/draft-request/{conv_id}")
def draft_request(conv_id: str, request: Request, config: Config = Depends(get_config)):
    return jobs.draft_request(config, llm_mod.llm_for(request), _model(config), conv_id)


@router.post("/ai/check-questions/{conv_id}")
def check_questions(conv_id: str, request: Request, config: Config = Depends(get_config)):
    return jobs.check_questions(config, llm_mod.llm_for(request), _model(config), conv_id)


class AskIn(BaseModel):
    question: str = Field(..., max_length=2000)


@router.post("/ai/ask", status_code=201)
def ask(body: AskIn, request: Request, config: Config = Depends(get_config)):
    return jobs.ask(config, llm_mod.llm_for(request), _model(config), body.question)


@router.get("/chats")
def list_chats(conn: sqlite3.Connection = Depends(get_conn)):
    return {"chats": [jobs.shape_chat(conn, c) for c in chats.all(conn)]}
