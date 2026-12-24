"""What routes share: a database connection per request, and the config."""
from __future__ import annotations

import sqlite3
from typing import Annotated, Iterator

from fastapi import Path, Request

from . import db
from .config import Config


def get_config(request: Request) -> Config:
    return request.app.state.config


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    """One connection and one transaction per request: committed if the route
    returns, rolled back if it raises."""
    write = request.method not in ("GET", "HEAD")
    with db.session(request.app.state.config.db_path, write=write) as conn:
        yield conn


# A row id in the address. Bounded so that a number SQLite cannot hold is a 422, not a crash.
RowId = Annotated[int, Path(ge=1, le=2**63 - 1)]
