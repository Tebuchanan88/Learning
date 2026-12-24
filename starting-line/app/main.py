"""The application. Run with: uvicorn --factory app.main:create_app"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import content, db, errors, security
from .config import Config, load_config
from .errors import error_response
from .routes import ai, distill, session, sources, today, workspace
from .store import sources as source_store

STATIC = Path(__file__).parent / "static"


def create_app(config: Config | None = None) -> FastAPI:
    config = config or load_config()
    content.load()  # fail at startup, not on the first request, if the routes are missing
    db.migrate(config.db_path)
    db.make_private(config.data_dir)
    with db.session(config.db_path) as conn:
        source_store.recover_interrupted(conn)

    app = FastAPI(title="Starting Line", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config = config
    app.state.throttle = security.Throttle()
    errors.install(app)
    security.install(app, config)

    for module in (session, workspace, sources, today, ai, distill):
        app.include_router(module.router, prefix="/api")

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def unknown_api(rest: str):
        return error_response(404, "not_found", "There is nothing at that address.")

    app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
    return app
