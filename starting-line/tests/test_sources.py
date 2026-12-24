from __future__ import annotations

from app import grounding
from app.ai import reading
from app.store import conflicts, search, sources, statements

from .test_parsing import make_docx, make_eml, make_pdf

NOTES = """Steering group, 3 November.

Sam Reyes said the product is to be held steady until the September budget round.

Priya Shah: we promised the wards the new rota view   ships
by March.

Dana Okoro thinks the March date is not realistic."""


def add(client, **extra) -> dict:
    r = client.post("/api/sources", json={"title": "Steering notes", "kind": "meeting", "text": NOTES, "occurred_on": "2026-11-03", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def test_paste_a_source(started):
    s = add(started)
    assert s["status"] == "pending" and s["chunks_total"] == 1 and s["char_count"] == len(NOTES) and "text" not in s
    full = started.get(f"/api/sources/{s['id']}").json()
    assert full["text"] == NOTES and full["statements"] == [] and full["read_extent"] == "None of it was read."
    assert [x["id"] for x in started.get("/api/sources").json()["sources"]] == [s["id"]]


def test_paste_is_validated(started):
    assert started.post("/api/sources", json={"text": "  \n "}).status_code == 422
    assert started.post("/api/sources", json={"text": "x", "kind": "gossip"}).status_code == 422
    assert started.post("/api/sources", json={"text": "x", "occurred_on": "3 Nov"}).status_code == 422
    untitled = started.post("/api/sources", json={"text": "First line here\nmore"}).json()
    assert untitled["title"] == "First line here"


def test_upload_several_files_and_report_each(started):
    files = [
        ("files", ("notes.txt", NOTES.encode(), "text/plain")),
        ("files", ("mail.eml", make_eml(), "message/rfc822")),
        ("files", ("strategy.pdf", make_pdf(["Grow the product in the north region"]), "application/pdf")),
        ("files", ("plan.docx", make_docx(["We will not build a mobile app this year."]), "application/octet-stream")),
        ("files", ("photo.png", b"\x89PNG", "image/png")),
        ("files", ("empty.txt", b"", "text/plain")),
    ]
    r = started.post("/api/sources/upload", files=files, data={"kind": "strategy"})
    assert r.status_code == 200, r.text
    body = r.json()
    by_name = {s["filename"]: s for s in body["added"]}
    assert set(by_name) == {"notes.txt", "mail.eml", "strategy.pdf", "plan.docx"}
    assert by_name["mail.eml"]["kind"] == "email" and by_name["mail.eml"]["occurred_on"] == "2026-11-03"
    assert by_name["notes.txt"]["kind"] == "strategy"
    assert {f["filename"] for f in body["failed"]} == {"photo.png", "empty.txt"}
    assert all(f["message"] for f in body["failed"])
    text = started.get(f"/api/sources/{by_name['strategy.pdf']['id']}").json()["text"]
    assert "Grow the product in the north region" in text


def test_upload_needs_files_and_respects_the_cap(started, monkeypatch):
    assert started.post("/api/sources/upload", data={"kind": "other"}, files=[]).status_code in (415, 422)
    monkeypatch.setattr("app.routes.sources.MAX_UPLOAD_BYTES", 10)
    r = started.post("/api/sources/upload", files=[("files", ("big.txt", b"x" * 50, "text/plain"))])
    assert r.json()["added"] == [] and "over 20 MB" in r.json()["failed"][0]["message"]


def test_statements_must_be_exact_pieces_of_the_source(started, conn):
    s = add(started)
    result = statements.file(conn, s["id"], [
        {"quote": "the product is to be held steady until the September budget round", "kind": "decision", "speaker": "Sam Reyes", "when_text": "3 November", "item_ids": ["A1.1", "ZZ9"]},
        {"quote": "we promised the wards the new rota view ships by March", "kind": "commitment", "speaker": "Priya Shah", "when_text": "last Tuesday", "item_ids": ["A1.3"]},
        {"quote": "the product will be shut down in September", "kind": "fact", "item_ids": ["A1.1"]},
        {"quote": "Dana Okoro thinks the March date is not realistic", "kind": "gossip", "item_ids": []},
        {"quote": "held steady until the September budget round", "kind": "decision", "item_ids": ["A1.2"]},
    ], route_id="A")
    assert len(result["added"]) == 2 and result["dropped"] == 2 and result["duplicates"] == 1
    assert result["item_ids"] == ["A1.1", "A1.2", "A1.3"]

    found = started.get("/api/statements", params={"source_id": s["id"]}).json()["statements"]
    for st in found:
        assert NOTES[st["start"]:st["end"]] == st["quote"]
        assert st["source_title"] == "Steering notes" and st["source_occurred_on"] == "2026-11-03"
    first, second = sorted(found, key=lambda x: x["start"])
    assert first["item_ids"] == ["A1.1", "A1.2"] and first["speaker"] == "Sam Reyes" and first["when_text"] == "3 November"
    assert second["quote"] == "we promised the wards the new rota view   ships\nby March"  # the source's own characters
    assert second["when_text"] == ""  # "last Tuesday" is not written in the source

    assert [x["id"] for x in started.get("/api/statements", params={"item_id": "A1.3"}).json()["statements"]] == [second["id"]]
    assert [x["id"] for x in started.get("/api/statements", params={"kind": "decision"}).json()["statements"]] == [first["id"]]
    assert started.get("/api/statements", params={"kind": "gossip"}).status_code == 422


def test_review_a_statement(started, conn):
    s = add(started)
    sid = statements.file(conn, s["id"], [{"quote": "we promised the wards the new rota view ships by March", "kind": "commitment", "item_ids": ["A1.3"]}])["added"][0]
    r = started.patch(f"/api/statements/{sid}", json={"status": "kept", "due_on": "2027-03-31", "item_ids": ["A1.3", "A1.4"]})
    assert r.json()["status"] == "kept" and r.json()["due_on"] == "2027-03-31" and r.json()["item_ids"] == ["A1.3", "A1.4"]
    assert started.patch(f"/api/statements/{sid}", json={"due_on": ""}).json()["due_on"] is None
    assert started.patch(f"/api/statements/{sid}", json={"due_on": "soon"}).status_code == 422
    assert started.patch(f"/api/statements/{sid}", json={"item_ids": ["B1.1"]}).status_code == 422  # not on route A
    assert started.patch("/api/statements/9999", json={"status": "kept"}).status_code == 404


def test_mentions_must_be_written_in_the_source(started, conn):
    s = add(started)
    result = statements.file_mentions(conn, s["id"], ["Sam Reyes", "Priya  Shah", "Alex Morgan", "Dan", "Sam Reyes"])
    assert result == {"added": ["Sam Reyes", "Priya Shah"], "dropped": 2}
    mentions = started.get("/api/mentions").json()["mentions"]
    assert [m["name"] for m in mentions] == ["Priya Shah", "Sam Reyes"]
    assert mentions[0]["sources"] == [{"id": s["id"], "title": "Steering notes", "occurred_on": "2026-11-03"}]


def test_conflicts_and_delete_cascade(started, conn):
    s = add(started)
    other = add(started, title="Email from Dana")
    started.put("/api/answers/A1.3", json={"text": "Nothing is promised to the wards."})
    a = statements.file(conn, s["id"], [{"quote": "we promised the wards the new rota view ships by March", "kind": "commitment", "item_ids": ["A1.3"]}])["added"][0]
    b = statements.file(conn, other["id"], [{"quote": "Dana Okoro thinks the March date is not realistic", "kind": "opinion", "item_ids": ["A1.3"]}])["added"][0]
    first = conflicts.add(conn, "A1.3", b, b_statement_id=a)
    assert first and conflicts.add(conn, "A1.3", a, b_statement_id=b) is None  # same pair, other order
    assert conflicts.add(conn, "A1.3", a, b_statement_id=a) is None
    assert conflicts.add(conn, "A1.3", a, b_statement_id=9999) is None
    second = conflicts.add(conn, "A1.3", a, b_answer_item_id="A1.3")
    assert second and conflicts.add(conn, "A1.3", a, b_answer_item_id="A1.4") is None  # no such answer

    listed = started.get("/api/conflicts", params={"status": "open"}).json()["conflicts"]
    assert len(listed) == 2
    pair = next(c for c in listed if c["id"] == first)
    assert {pair["a"]["statement"]["id"], pair["b"]["statement"]["id"]} == {a, b}
    mine = next(c for c in listed if c["id"] == second)
    assert mine["b"] == {"type": "answer", "answer": started.get("/api/answers").json()["answers"][0],
                         "judged_text": "Nothing is promised to the wards.", "changed_since": False}

    r = started.patch(f"/api/conflicts/{second}", json={"status": "settled", "settled_note": "Priya confirmed it in writing."})
    assert r.json()["status"] == "settled" and r.json()["settled_note"] == "Priya confirmed it in writing."
    assert len(started.get("/api/conflicts", params={"status": "open"}).json()["conflicts"]) == 1

    statements.file_mentions(conn, other["id"], ["Dana Okoro"])
    assert started.delete(f"/api/sources/{other['id']}").json() == {"deleted": True, "scrubbed": True}
    assert started.get(f"/api/sources/{other['id']}").status_code == 404
    assert [c["id"] for c in started.get("/api/conflicts").json()["conflicts"]] == [second]
    assert started.get("/api/mentions").json()["mentions"] == []
    assert [x["id"] for x in started.get("/api/statements").json()["statements"]] == [a]
    assert conn.execute("SELECT COUNT(*) FROM search_index WHERE source_id = ?", (other["id"],)).fetchone()[0] == 0
    assert started.delete(f"/api/sources/{other['id']}").status_code == 404


def test_reading_state_and_reread_keeps_reviewed_statements(started, conn):
    long_text = "\n\n".join(f"Paragraph {n}. " + "The ward managers asked for a simpler rota view. " * 40 for n in range(20))
    s = started.post("/api/sources", json={"title": "Long", "text": long_text}).json()
    assert s["chunks_total"] >= 3
    todo = sources.start_read(conn, s["id"], fresh=True)
    assert len(todo) == s["chunks_total"] and sources.start_read(conn, s["id"], fresh=True) is None  # already reading
    made = statements.file(conn, s["id"], [
        {"quote": "Paragraph 0. The ward managers asked for a simpler rota view.", "kind": "request", "item_ids": ["A1.1"]},
        {"quote": "Paragraph 1. The ward managers asked for a simpler rota view.", "kind": "request", "item_ids": ["A1.1"]},
        {"quote": "something the model made up entirely", "kind": "fact"},
    ], within=(todo[0]["start"], todo[0]["end"]))
    sources.chunk_done(conn, todo[0]["id"], dropped=made["dropped"])
    failed = sources.fail_read(conn, s["id"], "The Claude request failed.", chunk_id=todo[1]["id"])
    assert failed["status"] == "failed" and failed["chunks_done"] == 1 and failed["dropped_count"] == 1
    assert sources.read_extent(failed) == f"1 of {s['chunks_total']} parts were read; the rest was not."

    statements.update(conn, made["added"][0], status="kept")
    rest = sources.start_read(conn, s["id"], fresh=False)  # carry on: the read chunk is not read again
    assert len(rest) == s["chunks_total"] - 1
    for chunk in rest:
        sources.chunk_done(conn, chunk["id"])
    done = sources.finish_read(conn, s["id"])
    assert done["status"] == "read" and done["read_at"] and sources.read_extent(done) == "All of it was read."

    # Read again from the start. The lines stay, with their ids, until the whole source has been read;
    # then a line this read did not find again, and that nothing rests on, goes.
    again = sources.start_read(conn, s["id"], fresh=True)
    assert len(again) == s["chunks_total"]
    assert [x["id"] for x in statements.find(conn, source_id=s["id"])] == made["added"]
    assert sources.get(conn, s["id"])["dropped_count"] == 0
    for chunk in again:
        sources.chunk_done(conn, chunk["id"])
    assert sources.finish_read(conn, s["id"])["status"] == "read"
    assert [x["id"] for x in statements.find(conn, source_id=s["id"])] == [made["added"][0]]  # the kept one


def test_interrupted_reading_is_marked_failed_at_startup(started, conn, make_client):
    s = add(started)
    sources.start_read(conn, s["id"], fresh=True)
    assert reading.reserve(started.config, s["id"])  # a reader holds it
    assert started.delete(f"/api/sources/{s['id']}").status_code == 409  # not while it is being read
    reading.release(started.config, s["id"])
    restarted = make_client()
    after = restarted.get(f"/api/sources/{s['id']}").json()
    assert after["status"] == "failed" and "restarted" in after["error"]


def test_chunks_cover_the_text_and_overlap_a_little():
    text = "\n\n".join(f"Paragraph {n}: " + "word " * 300 for n in range(40))
    spans = grounding.split_chunks(text, target=5000, overlap=300)
    assert spans[0][0] == 0 and spans[-1][1] == len(text)
    for (a_start, a_end), (b_start, b_end) in zip(spans, spans[1:]):
        assert a_start < b_start <= a_end < b_end
        assert a_end - a_start <= 5000
    assert grounding.split_chunks("short text") == [(0, 10)]
    assert grounding.split_chunks("x" * 25000, target=10000, overlap=100)[-1][1] == 25000


def test_locate_quote_and_cited_lines(conn, started):
    assert grounding.locate_quote("One  two\nthree four five", "two three four") == (5, 19)
    assert grounding.locate_quote("One two three", "two  thre") is None  # too short to count
    assert grounding.locate_quote("alpha beta gamma delta", "beta gamma delta!") is None
    text = "The date is fixed. Later: the date is fixed."
    assert grounding.locate_quote(text, "the date is fixed", within=(19, len(text))) == (26, 43)

    lines = [{"text": "Held steady.", "refs": ["s1", "s99"]}, {"text": "Invented.", "refs": ["s99"]}, {"text": "No refs.", "refs": []}, {"text": " ", "refs": ["s1"]}]
    kept, removed = grounding.keep_cited(lines, {"s1", "a:A1.1"})
    assert kept == [{"text": "Held steady.", "refs": ["s1"]}] and removed == 3

    s = add(started)
    sid = statements.file(conn, s["id"], [{"quote": "Dana Okoro thinks the March date is not realistic", "kind": "opinion"}])["added"][0]
    started_answer = "A1.1"
    conn.execute("INSERT INTO answers (item_id, text, basis, updated_at) VALUES (?, 'Hold.', 'told', '2026-01-01T00:00:00.000Z')", (started_answer,))
    assert grounding.rests_on(conn, [f"s{sid}", "a:A1.1", "a:A9.9", "s555", "junk"]) == ["told", "document"]
    assert grounding.rests_on(conn, []) == []


def test_search_is_by_relevance_and_leaves_out_dismissed(started, conn):
    s = add(started)
    started.put("/api/answers/A1.3", json={"text": "The wards were promised a rota view."})
    ids = statements.file(conn, s["id"], [
        {"quote": "we promised the wards the new rota view ships by March", "kind": "commitment"},
        {"quote": "Dana Okoro thinks the March date is not realistic", "kind": "opinion"},
    ])["added"]
    found = search.search(conn, "What was promised to the wards?")
    assert {(h["kind"], str(h["ref"])) for h in found["hits"]} >= {("statement", str(ids[0])), ("answer", "A1.3"), ("chunk", "1")}
    assert found["left_out"] == 0
    statements.update(conn, ids[0], status="dismissed")
    assert ("statement", str(ids[0])) not in {(h["kind"], str(h["ref"])) for h in search.search(conn, "promised wards")["hits"]}
    capped = search.search(conn, "March rota wards", limit=1)
    assert len(capped["hits"]) == 1 and capped["left_out"] == capped["matched"] - 1 >= 1
    assert search.search(conn, "the of and")["hits"] == []
    assert search.search(conn, 'weird "quotes" AND (syntax*')["query"] == '"weird" OR "quotes" OR "syntax"'
