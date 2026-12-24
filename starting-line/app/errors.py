"""Every API error leaves as {"error": {"code", "message"}}."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.headers = status, code, message, headers


def not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"{what} was not found.")


def invalid(message: str) -> ApiError:
    return ApiError(422, "invalid", message)


def error_response(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status, headers=headers)


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_: Request, exc: ApiError):
        return error_response(exc.status, exc.code, exc.message, exc.headers)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed", 413: "too_large"}.get(exc.status_code, "http_error")
        return error_response(exc.status_code, code, str(exc.detail), getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        parts = []
        for err in exc.errors()[:5]:
            where = ".".join(str(p) for p in err.get("loc", []) if p != "body")
            parts.append(f"{where}: {err.get('msg', 'not valid')}" if where else err.get("msg", "not valid"))
        return error_response(422, "invalid", "The request was not valid. " + "; ".join(parts))

    @app.exception_handler(UnicodeEncodeError)
    async def _unstorable(_: Request, exc: UnicodeEncodeError):
        return error_response(422, "invalid", "That text holds half of a character pair, which cannot be stored. Nothing was saved. Remove the broken character and try again.")

    @app.exception_handler(Exception)
    async def _crash(_: Request, exc: Exception):
        return error_response(500, "server_error", "Something went wrong on the server. Nothing was saved by this request.")
