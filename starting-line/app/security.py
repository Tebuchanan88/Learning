"""Single-user sign-in, request checks and security headers.

- APP_PASSWORD set: POST /api/login sets a signed HttpOnly SameSite=Lax cookie.
- APP_PASSWORD unset: only clients on this machine (loopback) are served, and nothing
  that came through a proxy.
- Signing out is kept on the server: a copy of the cookie stops working.
- Every mutating request needs the header X-Requested-With: starting-line and,
  if it has a body, a JSON or multipart body. A browser cannot send that header
  across origins without a preflight, which is never granted.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import logging
import os
import secrets
import sqlite3
import threading
import time

from fastapi import Request
from starlette.responses import Response

from . import db
from .config import MAX_JSON_BYTES, MAX_LOGIN_BYTES, MAX_PASTE_BYTES, MAX_REQUEST_BYTES, SESSION_DAYS, Config
from .errors import error_response

log = logging.getLogger("starting_line")

COOKIE = "sl_session"
HEADER, HEADER_VALUE = "x-requested-with", "starting-line"
OPEN_PATHS = {"/api/login", "/api/me", "/api/healthz"}  # reachable without a session
MAX_FAILURES, WINDOW_SECONDS, MAX_DELAY_SECONDS = 5, 15 * 60, 60
MAX_HELD, MAX_HELD_EACH = 500, 250  # answers to wrong passwords held back at once: in all, and for one address
MAX_QUEUE_SECONDS = 10 * 60  # the longest one answer is held, however many from its address are held before it
SHORT_PASSWORD = 12
# Headers a proxy adds. uvicorn reads X-Forwarded-For and X-Forwarded-Proto, and only from an address it was told to trust.
FORWARDING_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip", "via", "x-forwarded-host", "x-forwarded-proto")
HSTS = "max-age=31536000"
NO_PASSWORD = ("No password is set, so Starting Line is closed. Set APP_PASSWORD and restart. To use it without a password on the "
               "machine it runs on, and only there, set STARTING_LINE_LOCAL_ONLY=1 instead. Never do that behind a reverse proxy.")
LOCAL_ONLY = ("No password is set, so Starting Line only answers requests made on the machine it runs on. "
              "Set APP_PASSWORD and restart to use it from anywhere else.")
LOCAL_ONLY_PROXY = ("This request came through a proxy: it carries a forwarding header (such as X-Forwarded-For, Forwarded or X-Real-IP). "
                    "No password is set, so Starting Line only answers requests made directly on the machine it runs on, and to it "
                    "everyone who comes through a proxy on that machine would look local. Set APP_PASSWORD and restart to use it behind a proxy.")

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
    """A signed token: v2.<expires>.<random>.<signature>. The random part makes each sign-in its
    own session, so signing one out leaves the others alone."""
    expires = int((now or time.time()) + SESSION_DAYS * 86400)
    payload = f"v2.{expires}.{secrets.token_urlsafe(12)}"
    return f"{payload}.{_sign(secret, payload)}"


def token_expires(secret: bytes, token: str | None) -> int:
    """When a correctly signed token runs out, or 0 if it is not one of ours. A cookie issued
    before sessions were told apart (v1.<expires>.<signature>) is still accepted until it runs out."""
    if not token or len(token) > 512:
        return 0
    parts = token.split(".")
    if len(parts) not in (3, 4) or parts[0] != ("v1" if len(parts) == 3 else "v2") or not parts[1].isdigit():
        return 0
    if not hmac.compare_digest(parts[-1].encode(), _sign(secret, ".".join(parts[:-1])).encode()):
        return 0
    return int(parts[1])


def token_valid(secret: bytes, token: str | None, now: float | None = None) -> bool:
    return token_expires(secret, token) > (now or time.time())


class SignedOut:
    """The sessions that were signed out, so that a copy of their cookie stops working. Only a
    digest of each cookie is kept, until the cookie would have run out anyway. Held in memory and
    in the database (table signed_out), so a restart does not bring a signed-out session back."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        with db.session(path) as conn:
            conn.execute("DELETE FROM signed_out WHERE expires_at <= ?", (int(time.time()),))
            self._digests = {r["token_hash"] for r in conn.execute("SELECT token_hash FROM signed_out")}

    @staticmethod
    def digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def add(self, token: str, expires: int) -> None:
        with db.session(self.path) as conn:
            conn.execute("INSERT OR IGNORE INTO signed_out (token_hash, expires_at) VALUES (?, ?)", (self.digest(token), expires))
            conn.execute("DELETE FROM signed_out WHERE expires_at <= ?", (int(time.time()),))
        with self._lock:
            self._digests.add(self.digest(token))

    def __contains__(self, token: str) -> bool:
        with self._lock:
            return self.digest(token) in self._digests


def sign_out(request: Request, config: Config) -> bool:
    """End the session this request carries, on the server. True if there was one to end."""
    token = request.cookies.get(COOKIE)
    expires = token_expires(signing_key(config), token)
    if expires <= time.time():
        return False
    request.app.state.signed_out.add(token, expires)
    return True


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
        if not config.local_only:
            return NO_PASSWORD
        return LOCAL_ONLY_PROXY if forwarded(request) else LOCAL_ONLY
    if cookie_secure(request, config) and not is_https(request):
        return ("This address is not https, so your browser will not keep you signed in. Put Starting Line behind https "
                "(the proxy must send X-Forwarded-Proto: https), or set COOKIE_SECURE=0 on a network you trust.")
    return ""


def clear_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax")


# ---- throttling of sign-in attempts ----

class Throttle:
    """Slows guessing and can never lock the owner out.

    Every password is checked, and the right one signs in at once, whatever came before it. A
    wrong one is recorded, and after a few from one address the answer to each further wrong one
    is held back: 2 seconds, then 4, 8 and so on, up to `max_delay`. So the wait falls on wrong
    guesses only. When wrong passwords are arriving from many addresses, an address keeps one
    free try only.

    Wrong guesses sent side by side from one address do not get round the wait: the answers held
    for an address are let go one after another, each after its own wait, so many at once take as
    long as the same number in turn (up to `max_queue` seconds for any one answer).

    Held answers cost the server a little each, so only `max_held` are held at once, and
    `max_held_each` for one address. A wrong guess beyond that is answered straight away. This
    slows whoever waits for the answer; it cannot stop a guesser who opens more connections
    than that, and nothing that always lets the right password in can. The length of the
    password is the defence against that."""

    def __init__(self, max_failures: int = MAX_FAILURES, window: int = WINDOW_SECONDS, max_delay: int = MAX_DELAY_SECONDS,
                 max_held: int = MAX_HELD, max_held_each: int = MAX_HELD_EACH, max_queue: int = MAX_QUEUE_SECONDS):
        self.max_failures, self.window, self.max_delay = max_failures, window, max_delay
        self.max_held, self.max_held_each, self.max_queue = max_held, max_held_each, max_queue
        self._free_at: dict[str, float] = {}  # address -> when the last answer now held for it is let go
        self._failures: dict[str, list[float]] = {}
        self._attempts: list[tuple[float, str, bool]] = []  # every recent try: (when, address, was it right)
        self._held: dict[str, int] = {}
        self._lock = threading.Lock()
        self._said_full = False
        self.sleep = asyncio.sleep  # tests put their own here

    def _recent(self, key: str, now: float) -> list[float]:
        kept = [t for t in self._failures.get(key, []) if now - t < self.window]
        if kept:
            self._failures[key] = kept
        else:
            self._failures.pop(key, None)
        return kept

    def _tried(self, client: str, now: float, right: bool) -> None:
        self._attempts = [a for a in self._attempts[-199:] if now - a[0] < self.window] + [(now, client, right)]

    def failed(self, client: str, now: float | None = None) -> int:
        """Record a wrong password. Returns how many seconds to hold the answer back."""
        now = now or time.time()
        with self._lock:
            if len(self._failures) > 10_000:  # many addresses: forget the ones whose window has passed
                for key in list(self._failures):
                    self._recent(key, now)
            busy = len(self._recent("*", now)) >= self.max_failures * 10
            self._recent(client, now)
            for key in (client, "*"):
                self._failures.setdefault(key, []).append(now)
                del self._failures[key][:-200]
            self._tried(client, now, False)
            over = len(self._failures[client]) - (1 if busy else self.max_failures)
            return min(self.max_delay, 2 ** min(over, 30)) if over > 0 else 0

    def succeeded(self, client: str, now: float | None = None) -> None:
        with self._lock:
            self._failures.pop(client, None)
            self._tried(client, now or time.time(), True)

    def hold(self, client: str, wait: float = 0, now: float | None = None) -> float | None:
        """Take a place among the held answers. Returns how many seconds to hold this one: its own
        `wait`, after every answer already held for the same address has been let go, so guesses
        sent at once wait in turn. None when there are too many held already; the answer is then
        given at once."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if sum(self._held.values()) >= self.max_held or self._held.get(client, 0) >= self.max_held_each:
                full, self._said_full = not self._said_full, True
            else:
                self._held[client] = self._held.get(client, 0) + 1
                delay = min(self.max_queue, max(0.0, self._free_at.get(client, now) - now) + wait)
                self._free_at[client] = now + delay
                return delay
        if full:
            log.warning("sign-in: so many wrong passwords are arriving that not every answer can be held back; "
                        "the ones over the limit (%s at once, %s for one address) are answered at once", self.max_held, self.max_held_each)
        return None

    def release(self, client: str) -> None:
        with self._lock:
            left = self._held.get(client, 0) - 1
            if left > 0:
                self._held[client] = left
            else:
                self._held.pop(client, None)
                self._free_at.pop(client, None)  # nothing is held for it now: the next wait starts from then

    def one_address(self, now: float | None = None) -> str:
        """The address every recent sign-in try came from, when more wrong passwords came from it
        than an address gets free and it is not this machine. Else ''. Signing in does not clear
        it: the owner reads this on Settings, after signing in."""
        now = now or time.time()
        with self._lock:
            recent = [a for a in self._attempts if now - a[0] < self.window]
        addresses = {a[1] for a in recent}
        if len(addresses) != 1 or sum(1 for a in recent if not a[2]) <= self.max_failures:
            return ""
        client = next(iter(addresses))
        return "" if _is_loopback_address(client) else client


# ---- a proxy the app was not told about ----

class ProxyWatch:
    """Notices, when a password is set, that the owner's requests come through a proxy the server
    was not told to believe. Then every visitor looks like the proxy, and wrong passwords from anyone
    lengthen the wait after a wrong password for everyone. Said once in the log, and on the
    Settings page for as long as the app runs."""

    def __init__(self) -> None:
        self.allow = os.environ.get("FORWARDED_ALLOW_IPS", "").strip()
        self.unbelieved = ""      # the sentence, once such a request has been seen
        self._said_shared = False

    def _how(self, address: str) -> str:
        now = f"FORWARDED_ALLOW_IPS is set to \u201c{self.allow}\u201d, which does not cover it" if self.allow else "FORWARDED_ALLOW_IPS is not set"
        return (f"Where the app runs, set FORWARDED_ALLOW_IPS to the proxy\u2019s address ({address}), or to * when nothing but the proxy "
                f"can reach the app, and restart. At the moment {now}.")

    def see(self, request: Request) -> None:
        if self.unbelieved:
            return
        client = client_host(request)
        sent = request.headers.get("x-forwarded-for")
        if sent is not None:
            if client in [part.strip() for part in sent.split(",")]:
                return  # the server took the visitor's address from the header: it believes the proxy
            self.unbelieved = ("Requests are arriving through a proxy (they carry X-Forwarded-For), but the server has not been told to believe it. "
                               f"So every visitor looks like the proxy ({client}), and a wrong password from anyone lengthens the wait after a wrong "
                               "password for everyone. " + self._how(client))
        elif "forwarded" in request.headers or "x-real-ip" in request.headers:
            self.unbelieved = ("Requests are arriving through a proxy that sends Forwarded or X-Real-IP, which the server does not read. "
                               f"So every visitor looks like the proxy ({client}), and a wrong password from anyone lengthens the wait after a wrong "
                               "password for everyone. Have the proxy send X-Forwarded-For and X-Forwarded-Proto. " + self._how(client))
        if self.unbelieved:
            log.warning("sign-in: %s", self.unbelieved)

    def shared(self, throttle: Throttle) -> str:
        """A sentence when every recent sign-in try came from one address that is not this machine."""
        address = "" if self.unbelieved else throttle.one_address()
        if not address:
            return ""
        sentence = (f"Every sign-in try in the last {throttle.window // 60} minutes came from one address, {address}, and several had the wrong password. "
                    "If Starting Line is behind a reverse proxy, that is the proxy\u2019s address and not the visitors\u2019. " + self._how(address)
                    + " If you reach it directly, this is one visitor trying passwords.")
        if not self._said_shared:
            self._said_shared = True
            log.warning("sign-in: %s", sentence)
        return sentence


def notices(request: Request, config: Config) -> list[str]:
    """Sentences for the Settings page about how sign-in is set up where the app runs. Empty when
    there is nothing to put right."""
    if not config.app_password:
        return []
    watch: ProxyWatch = request.app.state.proxy_watch
    out = [watch.unbelieved, watch.shared(request.app.state.throttle)]
    if len(config.app_password) < SHORT_PASSWORD:
        out.append(short_password_sentence())
    return [sentence for sentence in out if sentence]


def short_password_sentence() -> str:
    return (f"APP_PASSWORD is shorter than {SHORT_PASSWORD} characters. Wrong passwords are slowed, never locked out, "
            "so a short one can be found by guessing. Set a longer one where the app runs and restart.")


# ---- who is asking ----

def client_host(request: Request) -> str:
    return request.client.host if request.client else ""


def forwarded(request: Request) -> bool:
    """True when the request carries a header that a proxy adds."""
    return any(h in request.headers for h in FORWARDING_HEADERS)


def _is_loopback_address(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


def is_loopback(request: Request) -> bool:
    """True only for a direct connection from this machine. A request that
    came through a proxy (it carries a forwarding header) does not count,
    because the proxy itself would look local."""
    if forwarded(request) or not _is_loopback_address(client_host(request)):
        return False
    # The address the browser asked for must be local too. Otherwise another
    # website could point its own name at this machine and read the answers.
    host = request.headers.get("host", "").rsplit(":", 1)[0] if not request.headers.get("host", "").endswith("]") else request.headers.get("host", "")
    return host.lower() in ("localhost", "127.0.0.1", "[::1]")


def signed_in(request: Request, config: Config) -> bool:
    if not config.app_password:
        return config.local_only and is_loopback(request)
    token = request.cookies.get(COOKIE)
    return token_valid(signing_key(config), token) and token not in request.app.state.signed_out


def install(app, config: Config) -> None:
    app.state.throttle = Throttle()
    app.state.proxy_watch = ProxyWatch()
    app.state.signed_out = SignedOut(config.db_path)
    if config.app_password and len(config.app_password) < SHORT_PASSWORD:
        log.warning("sign-in: %s", short_password_sentence())

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Only the owner's own requests are looked at: anyone can put a forwarding header on a request,
        # and a stranger must not be able to make Settings say there is a proxy when there is none.
        if config.app_password and request.url.path.startswith("/api/") and signed_in(request, config):
            request.app.state.proxy_watch.see(request)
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
        if forwarded(request):
            return error_response(403, "local_only_proxy", LOCAL_ONLY_PROXY)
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
