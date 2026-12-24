"""Content, workspace, answers, seats, settings, export and delete-everything."""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import clock, content, db, security
from ..ai import reading
from ..ai.llm import status as llm_status
from ..config import DEFAULT_MODEL, Config
from ..db import DATA_TABLES, rows
from ..deps import get_config, get_conn
from ..errors import ApiError, invalid, not_found
from ..store import answers, seats, settings, workspace

router = APIRouter()

EMPTY_WORKSPACE = {"route": "", "product": "", "audience": "", "date": "", "position": "", "day_one": "",
                   "created_at": None, "last_seen_at": None, "since_at": None}


# ---- content ----

@router.get("/content")
def get_content():
    return content.load()


# ---- workspace ----

class WorkspaceIn(BaseModel):
    route: Literal["A", "B"] | None = None
    product: str | None = Field(None, max_length=1000)
    audience: str | None = Field(None, max_length=300)
    date: str | None = None
    position: str | None = Field(None, max_length=20000)
    day_one: str | None = Field(None, max_length=100000)


def _workspace_out(ws: dict | None) -> dict:
    return {**(ws or EMPTY_WORKSPACE), "exists": ws is not None}


@router.get("/workspace")
def get_workspace(conn: sqlite3.Connection = Depends(get_conn)):
    return _workspace_out(workspace.get(conn))


@router.put("/workspace")
def put_workspace(body: WorkspaceIn, conn: sqlite3.Connection = Depends(get_conn)):
    fields = body.model_dump(exclude_none=True)
    if fields.get("date") and not clock.is_iso_date(fields["date"]):
        raise invalid("Give the date as year-month-day, for example 2026-03-14.")
    for key in ("product", "audience"):
        if key in fields:
            fields[key] = fields[key].strip()
    return _workspace_out(workspace.update(conn, **fields))


@router.post("/workspace/seen")
def seen(conn: sqlite3.Connection = Depends(get_conn)):
    return _workspace_out(workspace.mark_seen(conn))


class DeleteIn(BaseModel):
    product: str = ""


@router.get("/workspace/position-history")
def position_history(conn: sqlite3.Connection = Depends(get_conn)):
    return {"history": workspace.position_history(conn)}


@router.get("/workspace/day-one-history")
def day_one_history(conn: sqlite3.Connection = Depends(get_conn)):
    return {"history": workspace.day_one_history(conn)}


@router.delete("/workspace")
def delete_workspace(body: DeleteIn, config: Config = Depends(get_config)):
    reading.reap(config)
    with db.session(config.db_path) as conn:
        ws = workspace.get(conn)
        expected = (ws["product"].strip() if ws else "") or "delete everything"
        if body.product.strip() != expected:
            raise ApiError(409, "confirm_mismatch", f"To delete everything, type exactly: {expected}")
        # Nothing may still be reading or checking: it would file into the emptied workspace.
        if reading.busy(config) or conn.execute("SELECT 1 FROM sources WHERE status = 'reading'").fetchone():
            raise ApiError(409, "reading", "A document is still being read or checked for disagreements. Stop the reading or wait for it to finish, then delete.")
        workspace.wipe(conn)
    # after the commit: rebuild the file so that none of the deleted text is left in it
    return db.delete_result(config.db_path)


# ---- answers ----

class AnswerIn(BaseModel):
    text: str | None = Field(None, max_length=50000)
    basis: Literal["guess", "told", "seen"] | None = None
    source: str | None = Field(None, max_length=300)
    waiting: bool | None = None
    waiting_on: str | None = Field(None, max_length=300)
    skipped: bool | None = None


def _need_item(item_id: str) -> None:
    if content.item(item_id) is None:
        raise not_found("That question")


@router.get("/answers")
def list_answers(conn: sqlite3.Connection = Depends(get_conn)):
    return {"answers": answers.all(conn)}


@router.put("/answers/{item_id}")
def put_answer(item_id: str, body: AnswerIn, conn: sqlite3.Connection = Depends(get_conn)):
    _need_item(item_id)
    return answers.put(conn, item_id, **body.model_dump(exclude_none=True))


@router.get("/answers/{item_id}/history")
def answer_history(item_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    _need_item(item_id)
    return {"history": answers.history(conn, item_id)}


# ---- seats ----

class SeatIn(BaseModel):
    name: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=200000)
    asked: list[str] | None = Field(None, max_length=500)
    request: str | None = Field(None, max_length=20000)
    questions: str | None = Field(None, max_length=20000)


@router.get("/seats")
def list_seats(conn: sqlite3.Connection = Depends(get_conn)):
    return {"seats": seats.all(conn)}


@router.put("/seats/{conv_id}")
def put_seat(conv_id: str, body: SeatIn, conn: sqlite3.Connection = Depends(get_conn)):
    if content.conversation(conv_id) is None:
        raise not_found("That seat")
    return seats.put(conn, conv_id, **body.model_dump(exclude_none=True))


# ---- settings ----

class SettingsIn(BaseModel):
    model: str | None = Field(None, max_length=100)


def _settings_out(conn: sqlite3.Connection, config: Config, request: Request) -> dict:
    """`sign_in_notes` and `storage_note` are sentences about where the app runs, for the owner to
    act on: a proxy the server was not told to believe, a short password, a SQLite too old to
    overwrite the search index. Empty when there is nothing to put right."""
    model, origin = settings.model(conn, config)
    return {"model": model, "model_source": origin, "default_model": DEFAULT_MODEL, "env_model": config.env_model,
            "fake_llm": config.fake_llm, "password_required": bool(config.app_password), "claude": llm_status(config),
            "sign_in_notes": security.notices(request, config), "storage_note": db.storage_note(config.db_path)}


@router.get("/settings")
def get_settings(request: Request, conn: sqlite3.Connection = Depends(get_conn), config: Config = Depends(get_config)):
    return _settings_out(conn, config, request)


@router.put("/settings")
def put_settings(body: SettingsIn, request: Request, conn: sqlite3.Connection = Depends(get_conn), config: Config = Depends(get_config)):
    if body.model is not None:
        model = body.model.strip()
        if model and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:@\[\]/-]*", model):
            raise invalid("That does not look like a model name. Use a name such as claude-opus-5-6, or leave it empty for the default.")
        settings.put(conn, "model", model)  # empty goes back to the default
    return _settings_out(conn, config, request)


# ---- export ----

@router.get("/export")
def export(conn: sqlite3.Connection = Depends(get_conn)):
    """Everything the PM has entered or loaded, as one JSON file."""
    data = {"app": "starting-line", "format": 1, "exported_at": clock.now()}
    for table in sorted(DATA_TABLES):
        data[table] = rows(conn.execute(f"SELECT * FROM {table}"))
    body = json.dumps(data, ensure_ascii=False, indent=1)
    name = f"starting-line-export-{clock.today().isoformat()}.json"
    return Response(body, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{name}"'})
