"""Routes that call Claude: reading a source, and the small jobs.

    POST /sources/{source_id}/read      read a source in the background (job 1, then job 2)
    POST /ai/find-conflicts/{item_id}   check one question's passages for disagreements again (job 2)
    POST /ai/question-answer/{item_id}  up to three questions about the PM's answer (job 3)
    POST /ai/draft-request/{conv_id}    a three-sentence ask for someone's time (job 4)
    POST /ai/ask                        answer a question over the material, with citations (job 5)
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

from .. import db
from ..ai import jobs, llm as llm_mod, reading
from ..config import LONG_SOURCE_PARTS, Config
from ..deps import RowId, get_conn, get_config
from ..errors import ApiError, not_found
from ..store import chats, settings, sources, workspace

router = APIRouter()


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


class AskIn(BaseModel):
    question: str = Field(..., max_length=2000)


@router.post("/ai/ask", status_code=201)
def ask(body: AskIn, request: Request, config: Config = Depends(get_config)):
    return jobs.ask(config, llm_mod.llm_for(request), _model(config), body.question)


@router.get("/chats")
def list_chats(conn: sqlite3.Connection = Depends(get_conn)):
    return {"chats": [jobs.shape_chat(conn, c) for c in chats.all(conn)]}
