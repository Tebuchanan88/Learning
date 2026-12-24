"""Direction and roadmap: drafts from the material, the PM's edits, and the versions they adopt.

    POST /distill/direction             draft a direction (job 6)
    POST /distill/roadmap               draft a roadmap (job 7)
    GET  /distillations?kind=           every version, newest first; for roadmap also "standing":
                                        the adopted direction, and the route's call if it is still to be made
    GET  /distillations/{id}
    PUT  /distillations/{id}            the PM's edits to a draft: {"content": {...}}
    POST /distillations/{id}/adopt      adopt it; a direction also becomes workspace.position

Every answer carries rests_on and the cited passages on each line, and
since_adopted: what is new since the adopted version (from the record).
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from .. import db
from ..ai import distill, llm as llm_mod
from ..config import Config
from ..deps import RowId, get_conn, get_config
from ..errors import ApiError, invalid, not_found
from ..store import distillations, settings

router = APIRouter()


def _model(config: Config) -> str:
    with db.session(config.db_path, write=False) as conn:
        return settings.model(conn, config)[0]


@router.post("/distill/direction", status_code=201)
def draft_direction(request: Request, config: Config = Depends(get_config)):
    return distill.draft_direction(config, llm_mod.llm_for(request), _model(config))


@router.post("/distill/roadmap", status_code=201)
def draft_roadmap(request: Request, config: Config = Depends(get_config)):
    return distill.draft_roadmap(config, llm_mod.llm_for(request), _model(config))


@router.get("/distillations")
def list_distillations(kind: str | None = None, conn: sqlite3.Connection = Depends(get_conn)):
    if kind and kind not in distillations.KINDS:
        raise invalid("That kind is not one of: direction, roadmap.")
    out = {"distillations": [distill.shape_one(conn, d) for d in distillations.find(conn, kind)]}
    if kind == "roadmap":
        out["standing"] = distill.roadmap_standing(conn)
    return out


@router.get("/distillations/{distillation_id}")
def get_distillation(distillation_id: RowId, conn: sqlite3.Connection = Depends(get_conn)):
    d = distillations.get(conn, distillation_id)
    if not d:
        raise not_found("That version")
    return distill.shape_one(conn, d)


class ContentIn(BaseModel):
    content: dict


@router.put("/distillations/{distillation_id}")
def put_distillation(distillation_id: RowId, body: ContentIn, conn: sqlite3.Connection = Depends(get_conn)):
    d = distillations.get(conn, distillation_id)
    if not d:
        raise not_found("That version")
    if d["status"] == "adopted":
        raise ApiError(409, "adopted", "An adopted version is a record and cannot be edited. Draft a new one to change it.")
    return distill.shape_one(conn, distillations.update_content(conn, distillation_id, distill.apply_edit(conn, d, body.content)))


@router.post("/distillations/{distillation_id}/adopt")
def adopt_distillation(distillation_id: RowId, conn: sqlite3.Connection = Depends(get_conn)):
    return distill.adopt(conn, distillation_id)
