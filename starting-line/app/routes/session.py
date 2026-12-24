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
async def login(body: Login, request: Request, config: Config = Depends(get_config)):
    """Every password is checked. The right one signs in at once; the answer to a wrong one is
    held back once there have been several (security.Throttle), so nobody is ever locked out."""
    if not config.app_password:
        raise ApiError(400, "no_password", "No password is set, so there is nothing to sign in to. On this machine the app is open.")
    throttle: security.Throttle = request.app.state.throttle
    client = security.client_host(request)
    if security.password_matches(config, body.password):
        throttle.succeeded(client)
        response = JSONResponse({"signed_in": True})
        security.set_cookie(response, request, config)
        return response
    wait, held = throttle.failed(client), False
    request.app.state.proxy_watch.shared(throttle)  # says in the log, once, when every try comes from one address
    # Wrong guesses sent at once from one address wait in turn: `delay` is this one's wait after those held before it.
    delay = throttle.hold(client, wait) if wait else None
    if delay is not None:
        wait = round(delay)
        try:
            await throttle.sleep(delay)
            held = True
        finally:
            throttle.release(client)
    said = f" After several wrong passwords each answer is held back; this one waited {wait} seconds. The right password is never made to wait." if held else ""
    raise ApiError(401, "wrong_password", "That password is not right." + said)


@router.post("/logout")
def logout(request: Request, config: Config = Depends(get_config)):
    """Ends the session on the server, so a copy of the cookie stops working, and clears it in the browser."""
    security.sign_out(request, config)
    response = JSONResponse({"signed_in": False})
    security.clear_cookie(response)
    return response
