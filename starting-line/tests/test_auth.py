from __future__ import annotations

import time

from app import security


def test_loopback_without_password_is_open(client):
    assert client.get("/api/me").json() == {"signed_in": True, "password_required": False}
    assert client.get("/api/workspace").status_code == 200


def test_remote_without_password_is_refused_and_told_why(make_client):
    remote = make_client(host="203.0.113.9")
    r = remote.get("/api/workspace")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "local_only"
    assert "APP_PASSWORD" in r.json()["error"]["message"]
    me = remote.get("/api/me").json()
    assert me["signed_in"] is False and "APP_PASSWORD" in me["reason"]
    assert remote.get("/api/healthz").json() == {"ok": True}


def test_proxied_request_is_not_treated_as_local(client):
    r = client.get("/api/workspace", headers={"X-Forwarded-For": "203.0.113.9"})
    assert r.status_code == 403


def test_local_request_under_another_sites_name_is_refused(client):
    assert client.get("/api/export", headers={"Host": "evil.example:8000"}).status_code == 403
    assert client.get("/api/export", headers={"Host": "localhost:8000"}).status_code == 200


def test_password_flow(make_client):
    c = make_client(password="correct horse")
    assert c.get("/api/workspace").status_code == 401
    assert c.get("/api/workspace").json()["error"]["code"] == "not_signed_in"
    assert c.get("/api/me").json() == {"signed_in": False, "password_required": True}

    bad = c.post("/api/login", json={"password": "nope"})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "wrong_password"

    ok = c.post("/api/login", json={"password": "correct horse"})
    assert ok.status_code == 200
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert c.get("/api/workspace").status_code == 200
    assert c.get("/api/me").json()["signed_in"] is True

    assert c.post("/api/logout").status_code == 200
    assert c.get("/api/workspace").status_code == 401


def test_forged_and_expired_cookies_are_refused(make_client):
    c = make_client(password="pw")
    c.cookies.set(security.COOKIE, security.make_token(b"another-secret"))
    assert c.get("/api/workspace").status_code == 401
    key = security.signing_key(c.config)
    c.cookies.set(security.COOKIE, security.make_token(key, now=time.time() - 40 * 86400))
    assert c.get("/api/workspace").status_code == 401
    c.cookies.set(security.COOKIE, security.make_token(key))
    assert c.get("/api/workspace").status_code == 200


def test_changing_the_password_signs_out_old_sessions(make_client):
    old = make_client(password="first password")
    assert old.post("/api/login", json={"password": "first password"}).status_code == 200
    cookie = old.cookies.get(security.COOKIE)
    new = make_client(password="second password")  # same data directory and secret
    new.cookies.set(security.COOKIE, cookie)
    assert new.get("/api/workspace").status_code == 401


def test_a_crash_is_answered_in_the_one_shape_with_security_headers(client, monkeypatch):
    from app.services import today

    def boom(conn):
        raise RuntimeError("boom")
    monkeypatch.setattr(today, "build", boom)
    r = client.get("/api/today")
    assert r.status_code == 500 and r.json()["error"]["code"] == "server_error"
    assert "boom" not in r.text
    assert r.headers["X-Content-Type-Options"] == "nosniff" and "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


def test_wrong_passwords_are_slowed_and_the_right_one_never_waits(make_client):
    c = make_client(password="pw")
    waits = []

    async def no_sleep(seconds):
        waits.append(seconds)
    c.app.state.throttle.sleep = no_sleep
    for _ in range(security.MAX_FAILURES):
        r = c.post("/api/login", json={"password": "x"})
        assert r.status_code == 401 and r.json()["error"]["message"] == "That password is not right."
    assert waits == []  # the first few are answered at once
    r = c.post("/api/login", json={"password": "x"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "wrong_password" and "held back" in r.json()["error"]["message"]
    c.post("/api/login", json={"password": "x"})
    assert waits == [2, 4]
    # the right password is checked and accepted at once, however many wrong ones came before it
    assert c.post("/api/login", json={"password": "pw"}).status_code == 200
    assert waits == [2, 4] and c.get("/api/workspace").status_code == 200


def test_throttle_forgets_after_the_window():
    t = security.Throttle(max_failures=2, window=60)
    assert [t.failed("a", now=1000), t.failed("a", now=1001), t.failed("a", now=1002), t.failed("a", now=1003)] == [0, 0, 2, 4]
    assert t.failed("b", now=1003) == 0  # another address has its own free tries
    assert t.failed("a", now=1070) == 0  # the window has passed


def test_mutations_need_the_header_and_a_json_body(make_client):
    bare = make_client(headers=None)
    r = bare.put("/api/workspace", json={"route": "A"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "missing_header"
    assert bare.get("/api/workspace").status_code == 200  # reads do not need it

    c = make_client()
    r = c.put("/api/workspace", content="route=A", headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 415
    r = c.put("/api/workspace", content="route=A", headers={"Content-Type": "text/plain"})
    assert r.status_code == 415


def test_security_headers_everywhere(client):
    for path in ("/", "/api/healthz", "/api/nothing-here"):
        r = client.get(path)
        csp = r.headers["content-security-policy"]
        assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
        assert "script-src 'self';" in csp
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["referrer-policy"] == "no-referrer"
    assert "Starting Line" in client.get("/").text


def test_errors_have_one_shape(client):
    r = client.get("/api/nothing-here")
    assert r.status_code == 404 and set(r.json()["error"]) == {"code", "message"}
    r = client.put("/api/workspace", json={"route": "Z"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid"
    r = client.put("/api/answers/NOPE", json={"text": "x"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


def test_secret_key_is_generated_once_and_kept(tmp_path, monkeypatch):
    from app.config import load_config
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("SECRET_KEY", raising=False)
    first = load_config().secret_key
    assert first and load_config().secret_key == first
    assert (tmp_path / "secret_key").exists()
