"""Sign in, sign out, who am I, health."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import security
from ..config import Config
from ..deps import get_config
from ..errors import ApiError

router = APIRouter()


class Login(BaseModel):
    password: str = Field("", max_length=1024)


@router.get("/healthz")
def healthz():
    return {"ok": True}


@router.get("/me")
def me(request: Request, config: Config = Depends(get_config)):
    signed_in = security.signed_in(request, config)
    out = {"signed_in": signed_in, "password_required": bool(config.app_password)}
    reason = "" if signed_in else security.closed_reason(request, config)
    if reason:
        out["reason"] = reason
    return out


@router.post("/login")
def login(body: Login, request: Request, config: Config = Depends(get_config)):
    if not config.app_password:
        raise ApiError(400, "no_password", "No password is set, so there is nothing to sign in to. On this machine the app is open.")
    throttle: security.Throttle = request.app.state.throttle
    client = security.client_host(request)
    wait = throttle.wait_seconds(client)
    if wait:
        raise ApiError(429, "too_many_attempts", f"Too many wrong passwords. Try again in {wait} second{'s' if wait != 1 else ''}.",
                       headers={"Retry-After": str(wait)})
    if not security.password_matches(config, body.password):
        throttle.failed(client)
        raise ApiError(401, "wrong_password", "That password is not right.")
    throttle.succeeded(client)
    response = JSONResponse({"signed_in": True})
    security.set_cookie(response, request, config)
    return response


@router.post("/logout")
def logout():
    response = JSONResponse({"signed_in": False})
    security.clear_cookie(response)
    return response
