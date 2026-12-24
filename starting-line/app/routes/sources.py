"""Library: sources, the statements and names found in them, and disagreements.

POST /sources/{id}/read (the Claude reading job) is not here; it lives in
routes/ai.py and calls the store functions in store/sources.py.
"""
from __future__ import annotations

import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .. import clock, content, db
from ..ai import reading
from ..config import MAX_TEXT_CHARS, MAX_UPLOAD_BYTES, Config
from ..deps import RowId, get_config, get_conn
from ..errors import ApiError, invalid, not_found
from ..parsing import ParseError, clean, one_line, parse_file, safe_filename
from ..store import conflicts, sources, statements, workspace

router = APIRouter()
Kind = Literal["strategy", "meeting", "email", "other"]


class SourceIn(BaseModel):
    title: str = Field("", max_length=300)
    kind: Kind = "other"
    author: str = Field("", max_length=300)
    occurred_on: str = ""
    text: str


def _title_from(text: str) -> str:
    first = next((line.strip() for line in text.split("\n") if line.strip()), "Untitled")
    return first if len(first) <= 80 else first[:79].rstrip() + "\u2026"


@router.get("/sources")
def list_sources(config: Config = Depends(get_config)):
    reading.reap(config)  # a source whose reader has died is not left saying "reading"
    with db.session(config.db_path, write=False) as conn:
        return {"sources": [{**s, "stopping": reading.stopping(config, s["id"])} for s in sources.all(conn)]}


@router.post("/sources", status_code=201)
def add_source(body: SourceIn, conn: sqlite3.Connection = Depends(get_conn)):
    text = clean(body.text)
    if not text:
        raise invalid("There is no text to add. Paste the text of the document, the notes or the email.")
    if len(text) > MAX_TEXT_CHARS:
        raise ApiError(413, "too_large", f"That text is over {MAX_TEXT_CHARS:,} characters, which is more than is read as one source. Add it in parts.")
    if body.occurred_on and not clock.is_iso_date(body.occurred_on):
        raise invalid("Give the date as year-month-day, for example 2026-03-14.")
    return sources.add(conn, title=one_line(body.title) or _title_from(text), text=text, kind=body.kind,
                       author=one_line(body.author), occurred_on=body.occurred_on)


@router.post("/sources/upload")
async def upload_sources(request: Request, config: Config = Depends(get_config)):
    """Several files in one multipart request (field name 'files'; optional field 'kind').
    Each file is added or refused on its own; the answer says which, and why.

    The files are received and opened with no database transaction open: an upload can take
    minutes and every other write would wait behind it. One short session at the end stores
    the ones that could be read."""
    form = await request.form(max_files=50, max_part_size=1024 * 1024)
    try:
        files = [f for f in form.getlist("files") if hasattr(f, "filename")]
        if not files:
            raise invalid("No files were sent. Choose one or more files to add.")
        chosen = str(form.get("kind") or "")
        if chosen and chosen not in sources.KINDS:
            raise invalid("That kind is not one of: strategy, meeting, email, other.")
        parsed_files, failed = [], []
        for upload in files:
            name = safe_filename(clean(upload.filename or "")) or "unnamed file"
            try:
                if upload.size is not None and upload.size > MAX_UPLOAD_BYTES:
                    raise ParseError(f"{name} is over 20 MB and was not added.")
                data = await upload.read(MAX_UPLOAD_BYTES + 1)
                if len(data) > MAX_UPLOAD_BYTES:
                    raise ParseError(f"{name} is over 20 MB and was not added.")
                parsed_files.append((name, await run_in_threadpool(parse_file, name, data)))
            except ParseError as exc:
                failed.append({"filename": name, "message": str(exc)})
    finally:
        await form.close()

    def store() -> list[dict]:
        with db.session(config.db_path) as conn:
            return [sources.add(conn, title=parsed.title, text=parsed.text, kind=parsed.kind or chosen or "other",
                                author=parsed.author, occurred_on=parsed.occurred_on, filename=name, note=parsed.note)
                    for name, parsed in parsed_files]
    added = await run_in_threadpool(store) if parsed_files else []
    return {"added": added, "failed": failed}


def _need_source(conn: sqlite3.Connection, source_id: int, with_text: bool = False) -> dict:
    source = sources.get(conn, source_id, with_text=with_text)
    if not source:
        raise not_found("That source")
    return source


@router.get("/sources/{source_id}")
def get_source(source_id: RowId, config: Config = Depends(get_config)):
    reading.reap(config)
    with db.session(config.db_path, write=False) as conn:
        source = _need_source(conn, source_id, with_text=True)
        source["read_extent"] = sources.read_extent(source)
        source["chunks"] = sources.chunks(conn, source_id, with_text=False)
        source["statements"] = sorted(statements.find(conn, source_id=source_id), key=lambda s: s["start"])
        source["mentions"] = [m["name"] for m in statements.mentions(conn, source_id)]
        source["stopping"] = reading.stopping(config, source_id)
        return source


class SourcePatch(BaseModel):
    occurred_on: str  # "" clears the date


@router.patch("/sources/{source_id}")
def patch_source(source_id: RowId, body: SourcePatch, conn: sqlite3.Connection = Depends(get_conn)):
    _need_source(conn, source_id)
    if body.occurred_on and not clock.is_iso_date(body.occurred_on):
        raise invalid("Give the date as year-month-day, for example 2026-03-14.")
    return sources.set_occurred_on(conn, source_id, body.occurred_on)


@router.delete("/sources/{source_id}")
def delete_source(source_id: RowId, config: Config = Depends(get_config)):
    reading.reap(config)
    with db.session(config.db_path) as conn:
        source = _need_source(conn, source_id)
        if source["status"] == "reading":
            raise ApiError(409, "reading", "This source is being read. Stop the reading or wait for it to finish, then remove it.")
        sources.delete(conn, source_id)
    # after the commit: rebuild the file so the removed text is not left in it
    return db.delete_result(config.db_path)


# ---- statements ----

class StatementIn(BaseModel):
    status: Literal["new", "kept", "dismissed"] | None = None
    due_on: str | None = None  # "" clears the date
    item_ids: list[str] | None = Field(None, max_length=60)
    outcome: Literal["", "done", "not_done", "dropped"] | None = None  # "" clears it
    outcome_note: str | None = Field(None, max_length=1000)
    speaker_confirmed: bool | None = None  # true: the PM says this person did say it
    speaker: Literal[""] | None = None     # "" takes the speaker off; a name cannot be typed in


@router.get("/statements")
def list_statements(item_id: str | None = None, kind: str | None = None, status: str | None = None,
                    source_id: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None, conn: sqlite3.Connection = Depends(get_conn)):
    if kind and kind not in statements.KINDS:
        raise invalid("That kind is not one of: " + ", ".join(statements.KINDS) + ".")
    if status and status not in statements.STATUSES:
        raise invalid("That status is not one of: new, kept, dismissed.")
    return {"statements": statements.find(conn, item_id=item_id, kind=kind, status=status, source_id=source_id)}


@router.get("/statements/unreviewed")
def unreviewed(conn: sqlite3.Connection = Depends(get_conn)):
    """Which questions have lines from the documents that the PM has not kept or dismissed yet."""
    return {"items": statements.unreviewed_items(conn)}


@router.patch("/statements/{statement_id}")
def patch_statement(statement_id: RowId, body: StatementIn, conn: sqlite3.Connection = Depends(get_conn)):
    if body.due_on and not clock.is_iso_date(body.due_on):
        raise invalid("Give the due date as year-month-day, for example 2026-03-14.")
    if body.item_ids is not None:
        ws = workspace.get(conn)
        allowed = content.item_ids(ws["route"] if ws and ws["route"] else None)
        unknown = [i for i in body.item_ids if i not in allowed]
        if unknown:
            raise invalid("These are not questions on your route: " + ", ".join(unknown) + ".")
    updated = statements.update(conn, statement_id, status=body.status, due_on=body.due_on or None,
                                clear_due=body.due_on == "", item_ids=body.item_ids,
                                outcome=body.outcome, outcome_note=clean(body.outcome_note) if body.outcome_note is not None else None,
                                speaker_confirmed=body.speaker_confirmed, clear_speaker=body.speaker == "")
    if not updated:
        raise not_found("That statement")
    return updated


@router.get("/mentions")
def list_mentions(conn: sqlite3.Connection = Depends(get_conn)):
    return {"mentions": statements.mentions(conn)}


# ---- conflicts ----

class ConflictIn(BaseModel):
    status: Literal["open", "settled"]
    settled_note: str | None = Field(None, max_length=5000)


@router.get("/conflicts")
def list_conflicts(status: str | None = None, item_id: str | None = None, conn: sqlite3.Connection = Depends(get_conn)):
    if status and status not in ("open", "settled"):
        raise invalid("That status is not one of: open, settled.")
    return {"conflicts": conflicts.find(conn, status=status, item_id=item_id)}


@router.patch("/conflicts/{conflict_id}")
def patch_conflict(conflict_id: RowId, body: ConflictIn, conn: sqlite3.Connection = Depends(get_conn)):
    updated = conflicts.settle(conn, conflict_id, status=body.status, settled_note=body.settled_note)
    if not updated:
        raise not_found("That disagreement")
    return updated
