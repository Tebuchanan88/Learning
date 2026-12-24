"""Weaknesses left over from the first build, each pinned by the failure it guards against."""
from __future__ import annotations

import logging
import time
import zlib

import pytest

from app import db, security
from app.ai import distill, schemas
from app.ai.llm import STAND_IN, STAND_IN_NOTE
from app.parsing import ParseError, parse_file
from app.store import sources, statements

from .test_ai_flows import Scripted, read
from .test_sources import NOTES, add


def quiet(client) -> list:
    """Held answers are not really waited for in tests; the waits asked for are returned."""
    waits = []

    async def no_sleep(seconds):
        waits.append(seconds)
    client.app.state.throttle.sleep = no_sleep
    return waits


def sign_in(client, password: str) -> None:
    r = client.post("/api/login", json={"password": password})
    assert r.status_code == 200
    # away from this machine the cookie is Secure, and the test client speaks plain http: carry it by hand
    if "secure" in r.headers["set-cookie"].lower():
        client.cookies.set(security.COOKIE, r.headers["set-cookie"].split(";")[0].split("=", 1)[1])


# ---- 1. the sign-in throttle ----

def test_a_shared_address_cannot_lock_the_right_password_out(make_client):
    """Behind a proxy the server was not told about, the owner and a guesser share one address.
    However many wrong passwords arrive, the right one signs in, and without a wait."""
    c = make_client(password="a long enough password", host="10.0.0.5")
    waits = quiet(c)
    for _ in range(40):
        assert c.post("/api/login", json={"password": "guess"}).status_code == 401
    assert max(waits) == security.MAX_DELAY_SECONDS and len(waits) == 40 - security.MAX_FAILURES
    before = len(waits)
    sign_in(c, "a long enough password")
    assert len(waits) == before


def test_only_so_many_answers_are_held_back_at_once(caplog):
    t = security.Throttle(max_held=3, max_held_each=2)
    assert t.hold("a") is not None and t.hold("a") is not None
    with caplog.at_level(logging.WARNING, logger="starting_line"):
        assert t.hold("a") is None  # one address cannot take every place
        assert t.hold("a") is None
    assert len([r for r in caplog.records if "held back" in r.getMessage()]) == 1  # said once
    assert t.hold("b") is not None and t.hold("c") is None  # nor can many addresses take more than the server will hold
    t.release("a")
    assert t.hold("c") is not None


def test_a_wrong_guess_over_the_limit_is_answered_at_once(make_client):
    c = make_client(password="a long enough password")
    waits = quiet(c)
    c.app.state.throttle.max_held = 0
    for _ in range(security.MAX_FAILURES + 2):
        r = c.post("/api/login", json={"password": "guess"})
        assert r.status_code == 401 and r.json()["error"]["message"] == "That password is not right."
    assert waits == []
    sign_in(c, "a long enough password")


def test_a_proxy_the_server_does_not_believe_is_said_in_the_log_and_on_settings(make_client, caplog, monkeypatch):
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    c = make_client(password="a long enough password", host="10.0.0.5")
    with caplog.at_level(logging.WARNING, logger="starting_line"):
        # a stranger can put the header on a request; that proves nothing and is not believed
        c.get("/api/me", headers={"X-Forwarded-For": "203.0.113.9"})
        assert not [r for r in caplog.records if "FORWARDED_ALLOW_IPS" in r.getMessage()]
        sign_in(c, "a long enough password")
        c.get("/api/me", headers={"X-Forwarded-For": "203.0.113.9"})
        c.get("/api/me", headers={"X-Forwarded-For": "203.0.113.10"})
    said = [r.getMessage() for r in caplog.records if "FORWARDED_ALLOW_IPS" in r.getMessage()]
    assert len(said) == 1 and "10.0.0.5" in said[0]  # at the owner's first request through it, and once
    notes = c.get("/api/settings").json()["sign_in_notes"]
    assert len(notes) == 1
    assert "FORWARDED_ALLOW_IPS to the proxy\u2019s address (10.0.0.5)" in notes[0] and "FORWARDED_ALLOW_IPS is not set" in notes[0]


def test_a_proxy_that_sends_headers_the_server_does_not_read_is_said_too(make_client):
    c = make_client(password="a long enough password", host="10.0.0.5")
    sign_in(c, "a long enough password")
    c.get("/api/me", headers={"X-Real-IP": "203.0.113.9"})
    assert "Have the proxy send X-Forwarded-For" in c.get("/api/settings").json()["sign_in_notes"][0]


def test_a_believed_proxy_and_a_direct_visitor_raise_nothing(make_client):
    # uvicorn, told to believe the proxy, gives the visitor's own address as the client
    c = make_client(password="a long enough password", host="203.0.113.9")
    sign_in(c, "a long enough password")
    c.get("/api/me", headers={"X-Forwarded-For": "203.0.113.9"})
    assert c.get("/api/settings").json()["sign_in_notes"] == []


def test_every_try_from_one_address_is_said_after_the_owner_signs_in(make_client, caplog, monkeypatch):
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    c = make_client(password="a long enough password", host="172.17.0.1")
    quiet(c)
    with caplog.at_level(logging.WARNING, logger="starting_line"):
        for _ in range(security.MAX_FAILURES + 1):
            c.post("/api/login", json={"password": "guess"})
        c.post("/api/login", json={"password": "guess"})
    assert len([r for r in caplog.records if "came from one address, 172.17.0.1" in r.getMessage()]) == 1
    sign_in(c, "a long enough password")
    notes = c.get("/api/settings").json()["sign_in_notes"]
    assert len(notes) == 1 and "172.17.0.1" in notes[0] and "FORWARDED_ALLOW_IPS" in notes[0] and "If you reach it directly" in notes[0]


def test_tries_from_this_machine_or_from_several_addresses_are_not_a_shared_address():
    t = security.Throttle(max_failures=2)
    for _ in range(5):
        t.failed("127.0.0.1")
    assert t.one_address() == ""
    t = security.Throttle(max_failures=2)
    for _ in range(5):
        t.failed("203.0.113.9")
    assert t.one_address() == "203.0.113.9"
    t.succeeded("198.51.100.7")
    assert t.one_address() == ""


def test_a_short_password_is_said(make_client, caplog):
    with caplog.at_level(logging.WARNING, logger="starting_line"):
        c = make_client(password="short")
    assert any("shorter than 12 characters" in r.getMessage() for r in caplog.records)
    sign_in(c, "short")
    assert any("shorter than 12 characters" in n for n in c.get("/api/settings").json()["sign_in_notes"])
    assert make_client().get("/api/settings").json()["sign_in_notes"] == []  # no password: nothing to say about sign-in


# ---- 2. local-only mode and proxies ----

@pytest.mark.parametrize("header", ["X-Forwarded-For", "Forwarded", "X-Real-IP"])
def test_local_only_mode_refuses_a_request_that_came_through_a_proxy_and_says_why(client, header):
    value = "for=203.0.113.9" if header == "Forwarded" else "203.0.113.9"
    r = client.get("/api/workspace", headers={header: value})
    assert r.status_code == 403 and r.json()["error"]["code"] == "local_only_proxy"
    message = r.json()["error"]["message"]
    assert "came through a proxy" in message and "APP_PASSWORD" in message
    r = client.put("/api/workspace", json={"route": "A"}, headers={header: value})
    assert r.status_code == 403 and r.json()["error"]["code"] == "local_only_proxy"
    me = client.get("/api/me", headers={header: value}).json()
    assert me["signed_in"] is False and "came through a proxy" in me["reason"]
    assert client.get("/api/workspace").status_code == 200  # the same machine, asked directly


# ---- 3. a restart in the middle of a read ----

def test_after_a_restart_the_failed_source_names_the_questions_still_waiting(started, conn, make_client):
    s = add(started)
    statements.file(conn, s["id"], [{"quote": "the product is to be held steady", "kind": "decision", "speaker": "", "when_text": "", "item_ids": ["A1.1"]}],
                    within=(0, len(NOTES)), route_id="A")
    sources.need_check(conn, s["id"], ["A1.1", "A1.3"])
    conn.execute("UPDATE sources SET status = 'reading' WHERE id = ?", (s["id"],))  # the app stopped here
    restarted = make_client()  # the same data directory
    after = restarted.get(f"/api/sources/{s['id']}").json()
    assert after["status"] == "failed" and after["error"] == "Reading stopped when the app restarted."
    assert "A1.1, A1.3" in after["check_note"] and "have not been checked for disagreements" in after["check_note"]


# ---- 4. a disagreement is with the answer that was sent ----

def test_a_disagreement_is_stored_against_the_answer_the_model_was_sent(started):
    started.put("/api/answers/A1.1", json={"text": "The product is growing fast.", "basis": "guess"})
    s = add(started)
    started.app.state.llm = Scripted(read=schemas.ReadOut(statements=[
        schemas.FoundStatement(quote="the product is to be held steady", kind="decision", speaker="", when_text="", item_ids=["A1.1"])], mentions=[]),
        conflicts=schemas.ConflictOut(pairs=[]))
    line = read(started, s["id"])["statements"][0]

    def slow_model(call):
        # the PM rewrites the answer while the model is working on the old one
        assert call.payload["answer"] == "The product is growing fast."
        started.put("/api/answers/A1.1", json={"text": "The product is held steady until September."})
        return schemas.ConflictOut(pairs=[schemas.Pair(a=f"s{line['id']}", b="answer")])
    started.app.state.llm = Scripted(conflicts=slow_model)
    assert started.post("/api/ai/find-conflicts/A1.1").json()["added"] == 1
    conflict = started.get("/api/conflicts").json()["conflicts"][0]
    assert conflict["answer_text"] == "The product is growing fast."
    assert conflict["b"]["judged_text"] == "The product is growing fast." and conflict["b"]["changed_since"] is True
    assert conflict["b"]["answer"]["text"] == "The product is held steady until September."


# ---- 5. the stand-in never carries a Claude model's name ----

def test_what_the_stand_in_makes_says_so(started):
    started.put("/api/settings", json={"model": "claude-opus-5-6"})
    started.put("/api/answers/A1.1", json={"text": "The product is held steady until September.", "basis": "told"})
    s = add(started)
    source = read(started, s["id"])
    assert source["read_note"] == STAND_IN_NOTE  # once, not once for each part
    direction = started.post("/api/distill/direction").json()
    roadmap = started.post("/api/distill/roadmap").json()
    chat = started.post("/api/ai/ask", json={"question": "Is the March date realistic?"}).json()
    for made in (direction, roadmap):
        assert made["model"] == STAND_IN and STAND_IN_NOTE in made["context_note"]
    assert STAND_IN_NOTE in chat["context_note"]
    asked = started.post("/api/ai/question-answer/A1.1").json()
    assert asked["served_note"] == STAND_IN_NOTE
    conv_id = next(r for r in started.get("/api/content").json()["routes"] if r["id"] == "A")["conversations"][0]["id"]
    assert started.post(f"/api/ai/draft-request/{conv_id}").json()["served_note"] == STAND_IN_NOTE
    for made in (source, direction, roadmap, chat, asked):
        assert "claude-" not in str(made)


def test_a_real_model_is_still_named(started):
    started.put("/api/answers/A1.1", json={"text": "The product is held steady until September.", "basis": "told"})
    started.app.state.llm = Scripted(direction=schemas.DirectionOut(value=[schemas.Line(text="The product is held steady.", refs=["a:A1.1"])],
                                                                    in_the_way=[], will_do=[], will_not_do=[], change_my_mind=[], gaps=[]))
    made = started.post("/api/distill/direction").json()
    assert made["model"] == "claude-opus-5-6" and STAND_IN_NOTE not in made["context_note"]


# ---- 6. signing out ends the session on the server ----

def test_a_copied_cookie_stops_working_after_sign_out(make_client):
    password = "a long enough password"
    c = make_client(password=password)
    sign_in(c, password)
    copied = c.cookies.get(security.COOKIE)
    other = make_client(password=password)  # a second browser, signed in on its own
    sign_in(other, password)
    assert other.cookies.get(security.COOKIE) != copied
    assert c.post("/api/logout").status_code == 200

    thief = make_client(password=password)
    thief.cookies.set(security.COOKIE, copied)
    assert thief.get("/api/workspace").status_code == 401 and thief.get("/api/me").json()["signed_in"] is False
    assert other.get("/api/workspace").status_code == 200  # the other session is left alone
    # and it stays signed out when the app starts again
    again = make_client(password=password)
    again.cookies.set(security.COOKIE, copied)
    assert again.get("/api/workspace").status_code == 401
    sign_in(again, password)
    assert again.get("/api/workspace").status_code == 200


def test_a_cookie_from_before_sessions_were_told_apart_still_works_and_can_be_signed_out(make_client):
    c = make_client(password="a long enough password")
    key = security.signing_key(c.config)
    payload = f"v1.{int(time.time()) + 3600}"
    old = f"{payload}.{security._sign(key, payload)}"
    c.cookies.set(security.COOKIE, old)
    assert c.get("/api/workspace").status_code == 200
    c.post("/api/logout")
    c.cookies.set(security.COOKIE, old)
    assert c.get("/api/workspace").status_code == 401


def test_signed_out_sessions_are_forgotten_once_they_would_have_run_out(make_client, conn):
    c = make_client(password="a long enough password")
    conn.execute("INSERT INTO signed_out (token_hash, expires_at) VALUES ('old', ?)", (int(time.time()) - 5,))
    sign_in(c, "a long enough password")
    c.post("/api/logout")
    assert [r["token_hash"] for r in conn.execute("SELECT token_hash FROM signed_out")] != [] and \
        "old" not in [r["token_hash"] for r in conn.execute("SELECT token_hash FROM signed_out")]


def test_delete_everything_does_not_bring_a_signed_out_session_back(make_client):
    password = "a long enough password"
    c = make_client(password=password)
    sign_in(c, password)
    copied = c.cookies.get(security.COOKIE)
    c.post("/api/logout")
    sign_in(c, password)
    assert c.request("DELETE", "/api/workspace", json={"product": "delete everything"}).json()["deleted"] is True
    assert "signed_out" not in c.get("/api/export").json()  # not the PM's material
    thief = make_client(password=password)
    thief.cookies.set(security.COOKIE, copied)
    assert thief.get("/api/workspace").status_code == 401


# ---- 7. a SQLite too old to overwrite the search index ----

def old_sqlite(conn) -> None:
    conn.execute("INSERT INTO search_index (search_index, rank) VALUES ('secure-delete', 0)")  # as an older SQLite leaves it


def test_this_sqlite_overwrites_the_search_index_and_nothing_is_said(started):
    assert db.index_overwrites(started.config.db_path) is True
    assert started.get("/api/settings").json()["storage_note"] == ""
    s = add(started)
    assert started.delete(f"/api/sources/{s['id']}").json() == {"deleted": True, "scrubbed": True}


def test_an_old_sqlite_is_said_on_settings_and_in_the_delete_result(started, conn, monkeypatch):
    old_sqlite(conn)
    assert db.index_overwrites(started.config.db_path) is False
    assert "older than 3.42" in started.get("/api/settings").json()["storage_note"]
    s = add(started)
    # the file was rebuilt, so the words are gone: nothing more to say about this delete
    assert started.delete(f"/api/sources/{s['id']}").json() == {"deleted": True, "scrubbed": True}
    # the file could not be rebuilt: the result says what may be left, in the file and in the index
    monkeypatch.setattr(db, "scrub", lambda path: False)
    s = add(started)
    out = started.delete(f"/api/sources/{s['id']}").json()
    assert out["deleted"] is True and out["scrubbed"] is False
    assert "could not be rebuilt" in out["note"] and "search index" in out["note"] and "older than 3.42" in out["note"]
    out = started.request("DELETE", "/api/workspace", json={"product": "The rota tool for ward managers"}).json()
    assert out["scrubbed"] is False and "could not be rebuilt" in out["note"]


def test_a_delete_that_could_not_rebuild_the_file_says_so_on_a_new_sqlite_too(started, monkeypatch):
    monkeypatch.setattr(db, "scrub", lambda path: False)
    s = add(started)
    out = started.delete(f"/api/sources/{s['id']}").json()
    assert out["note"] == db.NOT_REBUILT


def test_an_old_sqlite_is_logged_when_the_app_starts(tmp_path, caplog, monkeypatch):
    real = db.connect

    class Old:
        """A connection whose search index has no secure-delete option."""
        def __init__(self, conn):
            self._conn = conn

        def execute(self, sql, *args):
            if "'secure-delete'" in sql and sql.startswith("INSERT"):
                raise db.sqlite3.OperationalError("SQL logic error")
            return self._conn.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self._conn, name)
    monkeypatch.setattr(db, "connect", lambda path: Old(real(path)))
    with caplog.at_level(logging.WARNING, logger="starting_line"):
        db.migrate(tmp_path / "old.db")
    assert any("older than 3.42" in r.getMessage() for r in caplog.records)
    monkeypatch.setattr(db, "connect", real)
    assert db.index_overwrites(tmp_path / "old.db") is False


# ---- 8. a PDF that unpacks to far more than its size ----

def pdf_with_stream(stream: bytes, pages: int = 1) -> bytes:
    """A PDF whose pages all draw one compressed content stream."""
    body = zlib.compress(stream, 9)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Kids [{' '.join(f'{4 + i} 0 R' for i in range(pages))}] /Count {pages} >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    objects += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {4 + pages} 0 R >>".encode()] * pages
    objects.append(b"<< /Length " + str(len(body)).encode() + b" /Filter /FlateDecode >>\nstream\n" + body + b"\nendstream")
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for n, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n" + b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def text_stream(chars: int) -> bytes:
    return b"BT /F1 12 Tf (" + b"A" * chars + b") Tj ET"


def test_a_generated_pdf_is_read():
    parsed = parse_file("small.pdf", pdf_with_stream(b"BT /F1 12 Tf (The budget round is in September) Tj ET", pages=2))
    assert parsed.text == "The budget round is in September\n\nThe budget round is in September"


def test_a_small_pdf_whose_page_unpacks_past_the_limit_is_not_unpacked(monkeypatch):
    from app import parsing
    monkeypatch.setattr(parsing, "MAX_PDF_STREAM_BYTES", 2_000_000)
    data = pdf_with_stream(text_stream(5_000_000))  # a few kilobytes that unpack to five megabytes
    assert len(data) < 20_000
    with pytest.raises(ParseError, match="far more than a page should"):
        parse_file("bomb.pdf", data)


def test_a_pdf_is_stopped_inside_the_page_that_takes_it_over_the_text_cap(monkeypatch):
    from app import parsing
    monkeypatch.setattr(parsing, "MAX_TEXT_CHARS", 50_000)
    seen = []
    real = parsing.too_long
    monkeypatch.setattr(parsing, "too_long", lambda name: seen.append(name) or real(name))
    data = pdf_with_stream(text_stream(30_000), pages=200)  # 200 pages of one stream: six million characters in all
    assert len(data) < 40_000
    calls = []
    from pypdf import PageObject
    extract = PageObject.extract_text
    monkeypatch.setattr(PageObject, "extract_text", lambda self, *a, **k: calls.append(1) or extract(self, *a, **k))
    with pytest.raises(ParseError, match="more than is read as one source"):
        parse_file("long.pdf", data)
    assert len(calls) == 2 and seen == ["long.pdf"]  # stopped at the second page, not after all 200


def test_one_page_over_the_text_cap_is_stopped_before_its_text_is_kept(monkeypatch):
    from app import parsing
    monkeypatch.setattr(parsing, "MAX_TEXT_CHARS", 50_000)
    with pytest.raises(ParseError, match="more than is read as one source"):
        parse_file("page.pdf", pdf_with_stream(b"BT /F1 12 Tf " + (b"(" + b"A" * 1000 + b") Tj\n") * 200 + b"ET"))


# ---- 10. the adopted direction counts toward what one draft may send ----

def adopted_direction(client) -> dict:
    client.put("/api/answers/A1.1", json={"text": "The product is held steady until the September budget round.", "basis": "told"})
    s = add(client)
    read(client, s["id"])
    direction = client.post("/api/distill/direction").json()
    assert client.post(f"/api/distillations/{direction['id']}/adopt").status_code == 200
    return client.get(f"/api/distillations/{direction['id']}").json()


def sentences(direction: dict) -> list[str]:
    return [l["text"] for name in direction["content"]["sections"] for l in direction["content"]["sections"][name]]


def test_the_direction_takes_room_from_the_passages_and_the_note_says_so(started, monkeypatch):
    direction = adopted_direction(started)
    size = sum(len(t) for t in sentences(direction))
    passages = [s["quote"] for s in started.get("/api/statements").json()["statements"]]
    # room for the whole direction and the shortest passage only
    monkeypatch.setattr(distill, "CONTEXT_CHARS", size + min(len(q) for q in passages))
    roadmap = started.post("/api/distill/roadmap").json()
    assert f"{len(passages) - 1} filed passages were left out" in roadmap["context_note"]
    assert "The direction you adopted took part of the room." in roadmap["context_note"]
    assert "sentences of that direction" not in roadmap["context_note"] and "sentence of that direction" not in roadmap["context_note"]
    # had the direction not been counted, the same cap would have held every passage
    assert distill.CONTEXT_CHARS >= sum(len(q) for q in passages)


def test_a_direction_too_long_to_send_whole_says_which_part_was_left_out(started, monkeypatch, conn):
    direction = adopted_direction(started)
    texts = sentences(direction)
    assert len(texts) >= 2
    monkeypatch.setattr(distill, "CONTEXT_CHARS", len(texts[0]))
    with db.session(started.config.db_path, write=False) as c:
        ctx = distill.build_context(c, "A", distill.distillations.latest_adopted(c, "direction"), with_direction=True)
    sent = [e for e in ctx["entries"] if e["type"] == "direction"]
    left = len(texts) - len(sent)
    assert sent and left >= 1 and sent[0]["ref"].endswith(".1")  # a sentence keeps its number
    assert sum(len(e["text"]) for e in sent) <= len(texts[0])
    note = " ".join(ctx["note"])
    assert f"{left} {'sentence' if left == 1 else 'sentences'} of that direction {'was' if left == 1 else 'were'} left out" in note
    assert not [e for e in ctx["entries"] if e["type"] == "statement"]  # and no room is left for passages
    roadmap = started.post("/api/distill/roadmap").json()
    assert "left out because the direction is too long to send whole" in roadmap["context_note"]


def test_a_direction_that_fits_is_sent_whole_and_nothing_is_said_about_it(started):
    direction = adopted_direction(started)
    roadmap = started.post("/api/distill/roadmap").json()
    assert f"The direction you adopted (version {direction['version']}) was sent too" in roadmap["context_note"]
    assert "left out" not in roadmap["context_note"]


# ---- the schema change ----

def test_data_from_before_signing_out_was_kept_migrates(tmp_path):
    """A database at schema version 4, and a cookie issued before sessions were told apart."""
    from fastapi.testclient import TestClient

    from app.config import Config
    from app.main import create_app

    from .conftest import HEADERS
    path = tmp_path / "starting-line.db"
    conn = db.connect(path)
    conn.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
    for number, script in enumerate(db.MIGRATIONS[:4], start=1):
        conn.executescript("BEGIN IMMEDIATE;\n" + script + f"\nINSERT INTO schema_version (version, applied_at) VALUES ({number}, 'then');\nCOMMIT;")
    conn.execute("INSERT INTO workspace (id, route, product, created_at) VALUES (1, 'A', 'The rota tool', 'then')")
    conn.close()
    assert db.migrate(path) == len(db.MIGRATIONS) >= 5
    config = Config(data_dir=tmp_path, app_password="a long enough password", secret_key=b"k", env_model="", fake_llm=True, cookie_secure=None)
    with TestClient(create_app(config), client=("127.0.0.1", 50000), headers=HEADERS, base_url="http://127.0.0.1:8000") as client:
        payload = f"v1.{int(time.time()) + 3600}"
        client.cookies.set(security.COOKIE, f"{payload}.{security._sign(security.signing_key(config), payload)}")
        assert client.get("/api/workspace").json()["product"] == "The rota tool"  # still signed in, data still there
        assert client.post("/api/logout").status_code == 200
        client.cookies.set(security.COOKIE, f"{payload}.{security._sign(security.signing_key(config), payload)}")
        assert client.get("/api/workspace").status_code == 401
