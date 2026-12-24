"""Single-user sign-in, request checks and security headers.

- APP_PASSWORD set: POST /api/login sets a signed HttpOnly SameSite=Lax cookie.
- APP_PASSWORD unset: only clients on this machine (loopback) are served.
- Every mutating request needs the header X-Requested-With: starting-line and,
  if it has a body, a JSON or multipart body. A browser cannot send that header
  across origins without a preflight, which is never granted.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import math
import threading
import time

from fastapi import Request
from starlette.responses import Response

from .config import MAX_JSON_BYTES, MAX_LOGIN_BYTES, MAX_PASTE_BYTES, MAX_REQUEST_BYTES, SESSION_DAYS, Config
from .errors import error_response

log = logging.getLogger("starting_line")

COOKIE = "sl_session"
HEADER, HEADER_VALUE = "x-requested-with", "starting-line"
OPEN_PATHS = {"/api/login", "/api/me", "/api/healthz"}  # reachable without a session
MAX_FAILURES, WINDOW_SECONDS, MAX_DELAY_SECONDS = 5, 15 * 60, 60
HSTS = "max-age=31536000"
NO_PASSWORD = ("No password is set, so Starting Line is closed. Set APP_PASSWORD and restart. To use it without a password on the "
               "machine it runs on, and only there, set STARTING_LINE_LOCAL_ONLY=1 instead. Never do that behind a reverse proxy.")
LOCAL_ONLY = ("No password is set, so Starting Line only answers requests made on the machine it runs on. "
              "Set APP_PASSWORD and restart to use it from anywhere else.")

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
}


# ---- the session cookie ----

def _sign(secret: bytes, payload: str) -> str:
    return hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()


def make_token(secret: bytes, now: float | None = None) -> str:
    expires = int((now or time.time()) + SESSION_DAYS * 86400)
    payload = f"v1.{expires}"
    return f"{payload}.{_sign(secret, payload)}"


def token_valid(secret: bytes, token: str | None, now: float | None = None) -> bool:
    if not token or token.count(".") != 2:
        return False
    version, expires, signature = token.split(".")
    if version != "v1" or not expires.isdigit():
        return False
    if not hmac.compare_digest(signature, _sign(secret, f"{version}.{expires}")):
        return False
    return int(expires) > (now or time.time())


def password_matches(config: Config, given: str) -> bool:
    """Constant-time compare, on digests so length does not leak either."""
    a = hashlib.sha256(config.app_password.encode()).digest()
    b = hashlib.sha256((given or "").encode()).digest()
    return hmac.compare_digest(a, b) and bool(config.app_password)


def signing_key(config: Config) -> bytes:
    """The key that signs the session cookie. It is derived from the secret and the password,
    so changing APP_PASSWORD signs out every browser that held the old one."""
    return hmac.new(config.secret_key, b"session:" + config.app_password.encode(), hashlib.sha256).digest()


def is_https(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"


def cookie_secure(request: Request, config: Config) -> bool:
    """The Secure flag. COOKIE_SECURE decides if it is set. Otherwise the cookie is Secure unless the
    request came straight from this machine over plain http: a proxy that ends TLS may not say so,
    and a cookie sent once in clear on another network is a session given away."""
    if config.cookie_secure is not None:
        return config.cookie_secure
    return is_https(request) or not is_loopback(request)


def set_cookie(response: Response, request: Request, config: Config) -> None:
    response.set_cookie(COOKIE, make_token(signing_key(config)), max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax",
                        secure=cookie_secure(request, config), path="/")


def closed_reason(request: Request, config: Config) -> str:
    """Why nobody can sign in from here, as a sentence, or '' when they can."""
    if not config.app_password:
        return LOCAL_ONLY if config.local_only else NO_PASSWORD
    if cookie_secure(request, config) and not is_https(request):
        return ("This address is not https, so your browser will not keep you signed in. Put Starting Line behind https "
                "(the proxy must send X-Forwarded-Proto: https), or set COOKIE_SECURE=0 on a network you trust.")
    return ""


def clear_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax")


# ---- throttling of sign-in attempts ----

class Throttle:
    """Slows guessing without locking the owner out.

    After a few wrong passwords from one address, each further try from that address has to wait:
    2 seconds, then 4, 8 and so on, up to `max_delay`. A try made during the wait is refused
    unchecked and does not lengthen it, so the wait always ends and the right password then works.
    Wrong passwords from other addresses never refuse an address that has none of its own; when
    there are many of them, an address just loses its free tries."""

    def __init__(self, max_failures: int = MAX_FAILURES, window: int = WINDOW_SECONDS, max_delay: int = MAX_DELAY_SECONDS):
        self.max_failures, self.window, self.max_delay = max_failures, window, max_delay
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        kept = [t for t in self._failures.get(key, []) if now - t < self.window]
        if kept:
            self._failures[key] = kept
        else:
            self._failures.pop(key, None)
        return kept

    def wait_seconds(self, client: str, now: float | None = None) -> int:
        now = now or time.time()
        with self._lock:
            mine = self._recent(client, now)
            busy = len(self._recent("*", now)) >= self.max_failures * 10
            free = 1 if busy else self.max_failures
            if len(mine) < free:
                return 0
            delay = min(self.max_delay, 2 ** min(len(mine) - free + 1, 30))
            left = delay - (now - mine[-1])
            return math.ceil(left) if left > 0 else 0

    def failed(self, client: str, now: float | None = None) -> None:
        now = now or time.time()
        with self._lock:
            if len(self._failures) > 10_000:  # many addresses: forget the ones whose window has passed
                for key in list(self._failures):
                    self._recent(key, now)
            for key in (client, "*"):
                self._failures.setdefault(key, []).append(now)
                del self._failures[key][:-200]

    def succeeded(self, client: str) -> None:
        with self._lock:
            self._failures.pop(client, None)


# ---- who is asking ----

def client_host(request: Request) -> str:
    return request.client.host if request.client else ""


def is_loopback(request: Request) -> bool:
    """True only for a direct connection from this machine. A request that
    came through a proxy (it carries a forwarding header) does not count,
    because the proxy itself would look local."""
    if any(h in request.headers for h in ("x-forwarded-for", "forwarded", "x-real-ip", "via", "x-forwarded-host", "x-forwarded-proto")):
        return False
    try:
        if not ipaddress.ip_address(client_host(request)).is_loopback:
            return False
    except ValueError:
        return False
    # The address the browser asked for must be local too. Otherwise another
    # website could point its own name at this machine and read the answers.
    host = request.headers.get("host", "").rsplit(":", 1)[0] if not request.headers.get("host", "").endswith("]") else request.headers.get("host", "")
    return host.lower() in ("localhost", "127.0.0.1", "[::1]")


def signed_in(request: Request, config: Config) -> bool:
    if not config.app_password:
        return config.local_only and is_loopback(request)
    return token_valid(signing_key(config), request.cookies.get(COOKIE))


def install(app, config: Config) -> None:
    @app.middleware("http")
    async def guard(request: Request, call_next):
        response = await _check(request, config)
        if response is None:
            try:
                response = await call_next(request)
            except Exception:  # answered here so that a crash still carries the security headers
                log.exception("unhandled error on %s %s", request.method, request.url.path)
                response = error_response(500, "server_error", "Something went wrong on the server. Nothing was saved by this request.")
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        if is_https(request):
            response.headers.setdefault("Strict-Transport-Security", HSTS)
        return response

    app.add_middleware(BodyLimit)  # added last, so it is outermost: bytes are counted before anything reads them


async def _check(request: Request, config: Config):
    path = request.url.path
    if not path.startswith("/api/"):
        return None  # static files hold no data
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if request.headers.get(HEADER, "") != HEADER_VALUE:
            return error_response(403, "missing_header", "This request did not come from the app. Send the header X-Requested-With: starting-line.")
        length = request.headers.get("content-length", "")
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        has_body = (length.isdigit() and int(length) > 0) or "transfer-encoding" in request.headers
        if (has_body or content_type) and content_type not in ("application/json", "multipart/form-data"):
            return error_response(415, "bad_content_type", "Send JSON or a multipart upload.")
    if path in OPEN_PATHS:
        return None
    if not config.app_password:
        if not config.local_only:
            return error_response(403, "no_password", NO_PASSWORD)
        if is_loopback(request):
            return None
        return error_response(403, "local_only", LOCAL_ONLY)
    if not signed_in(request, config):
        return error_response(401, "not_signed_in", "Sign in to continue.")
    return None


# ---- how much a request may send ----

TOO_LARGE = "That is too much to send in one request."
TOO_LARGE_UPLOAD = "That is too much to send in one go. Upload fewer files at a time."


def body_limit(path: str) -> tuple[int, str]:
    if path == "/api/sources/upload":
        return MAX_REQUEST_BYTES, TOO_LARGE_UPLOAD
    if path == "/api/sources":
        return MAX_PASTE_BYTES, "That text is too long to add in one go. Add it in parts."
    if path == "/api/login":
        return MAX_LOGIN_BYTES, TOO_LARGE
    return MAX_JSON_BYTES, TOO_LARGE


class _TooLarge(Exception):
    pass


class BodyLimit:
    """Counts the bytes of a request body as they arrive and stops at the limit for that address.
    Content-Length is checked first, but not trusted: a chunked body has none. Once the limit is
    passed the answer is 413, whatever the application makes of its interrupted read."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH", "DELETE"):
            return await self.app(scope, receive, send)
        limit, sentence = body_limit(scope["path"])
        refusal = error_response(413, "too_large", sentence, headers={**SECURITY_HEADERS, "Cache-Control": "no-store", "Connection": "close"})
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            return await refusal(scope, receive, send)
        seen, over, answered = 0, False, False

        async def counted():
            nonlocal seen, over
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    over = True
                    raise _TooLarge()
            return message

        async def guarded(message):
            nonlocal answered
            if not over:
                return await send(message)
            if not answered:  # in place of whatever the application says about its interrupted read
                answered = True
                await refusal(scope, receive, send)

        try:
            await self.app(scope, counted, guarded)
        except Exception:
            if not over:
                raise
        if over and not answered:
            await refusal(scope, receive, send)
