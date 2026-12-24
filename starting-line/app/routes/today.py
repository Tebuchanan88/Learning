"""Today and the brief."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from ..deps import get_conn
from ..errors import ApiError
from ..services import brief as brief_service
from ..services import today as today_service

router = APIRouter()


@router.get("/today")
def today(conn: sqlite3.Connection = Depends(get_conn)):
    return today_service.build(conn)


def _brief(conn: sqlite3.Connection) -> dict:
    brief = brief_service.build(conn)
    if brief is None:
        raise ApiError(409, "setup_needed", "Pick your starting line first. The brief is written from your answers on that route.")
    return brief


@router.get("/brief")
def get_brief(conn: sqlite3.Connection = Depends(get_conn)):
    return _brief(conn)


@router.get("/brief.md")
def get_brief_markdown(conn: sqlite3.Connection = Depends(get_conn)):
    text = brief_service.markdown(_brief(conn))
    return Response(text, media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="brief.md"'})
